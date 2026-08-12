import logging

from odoo import api, models
from odoo.fields import Command

_logger = logging.getLogger(__name__)

BACKFILL_CRON_XMLID = (
    'cc_textile_set_builder.ir_cron_cc_textile_backfill_public_categories'
)
# Each phase walks its model in ascending id and remembers where it stopped, so
# a run can be interrupted, resumed or repeated without redoing work and
# without depending on "is the category missing?" guesswork (existing bundles
# already carry the Bundles root, which would make such a check skip them).
CURSOR_PARAM = 'cc_textile_set_builder.backfill_%s_cursor'
BATCH_SIZE = 200
# Ceiling on one run: 100 x 200 = 20k records, enough to finish any realistic
# catalogue in a single pass while still bounding the transaction.
MAX_BATCHES = 100


class CcTextileBundle(models.Model):
    _inherit = 'cc.textile.bundle'

    # ------------------------------------------------------------------
    # Template inference
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_backfill_template_index(self, ctx=None):
        """``{(company_id|False, frozenset(role ids)): templates}``, built once.

        Searching the templates per kit was the backfill's hot spot; the whole
        table is small, so index it up front and answer each kit with a dict
        lookup. Keyed by company because a company template and a shared one
        may legitimately carry the same roles.
        """
        if ctx is not None and 'template_index' in ctx:
            return ctx['template_index']
        index = {}
        for template in self.env['cc.textile.bundle.template'].search([]):
            if not template.line_ids:
                continue
            key = (template.company_id.id or False,
                   frozenset(template.line_ids.role_categ_id.ids))
            index[key] = index.get(key, template.browse()) | template
        if ctx is not None:
            ctx['template_index'] = index
        return index

    @api.model
    def _cc_textile_lookup_template(self, index, company, role_categ_ids):
        """Resolve a set kit's template from its component roles.

        Kits created before the builder recorded ``cc_textile_template_id``
        still carry the answer implicitly: every component's product category
        *is* its role. Returns an empty recordset when nothing matches or when
        several templates share the same roles -- the caller then falls back to
        the bare ``Sets`` root rather than guessing.
        """
        Template = self.env['cc.textile.bundle.template']
        if not role_categ_ids:
            return Template
        key = frozenset(role_categ_ids)
        candidates = Template.browse()
        for company_id in (company.id, False):
            candidates |= index.get((company_id, key), Template)
        return candidates if len(candidates) == 1 else Template

    def _cc_textile_infer_bundle_template(self):
        """Single-record convenience wrapper around the indexed lookup."""
        self.ensure_one()
        return self._cc_textile_lookup_template(
            self._cc_textile_backfill_template_index(),
            self.company_id,
            self.line_ids.product_id.product_tmpl_id.categ_id.ids,
        )

    # ------------------------------------------------------------------
    # Cron entry point
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_backfill_phases(self):
        """Ordered ``(name, runner)`` pairs the backfill cron walks.

        Extension point: a module that needs its own one-shot pass appends a
        phase here (each phase gets its own cursor via ``CURSOR_PARAM``) and
        re-arms the cron with ``_cc_textile_backfill_restart([its name])``.
        """
        return [
            ('set', self._cc_textile_backfill_sets),
            ('bundle', self._cc_textile_backfill_bundles),
            ('piece', self._cc_textile_backfill_pieces),
        ]

    @api.model
    def _cc_textile_cron_backfill_website_categories(self, max_batches=MAX_BATCHES):
        """One-shot backfill of website categories on records built earlier.

        Phases run in order -- sets, then bundles, then loose pieces -- because
        a bundle's template children are derived from the templates its member
        sets were just given. A single call keeps taking batches until every
        phase is exhausted, so one "Run Manually" click finishes the job; the
        batch cap bounds one run on a very large database and the stored
        cursors let the next run pick up exactly where this one stopped.

        The phases this module ships write only ``public_categ_ids`` and
        ``cc_textile_template_id``. Nothing is published, renamed, repriced or
        restocked: publishing is a risk only on *create* (see
        ``_cc_textile_create_kit``), and this is all writes to existing
        records. Other modules may append phases with their own writes -- see
        ``_cc_textile_backfill_phases``.
        """
        ctx = self._cc_textile_backfill_ctx()
        if not ctx['bundle_public_root'] or not ctx['set_public_root']:
            _logger.warning(
                'Bundle/Set website categories are missing; skipping the '
                'category backfill. Reinstall cc_textile_set_builder data to '
                'restore them.'
            )
            self._cc_textile_backfill_finish()
            return 0

        phases = self._cc_textile_backfill_phases()
        totals = {name: 0 for name, _runner in phases}

        def summary():
            return ', '.join('%d %s' % (totals[name], name) for name in totals)
        for _batch in range(max(1, max_batches)):
            for phase, runner in phases:
                done = runner(ctx)
                if done:
                    totals[phase] += done
                    break
            else:
                # Every phase came up empty: there is nothing left to do.
                self._cc_textile_backfill_finish(sum(totals.values()))
                _logger.info(
                    'Bundle backfill complete (%s); cron disabled.', summary())
                return sum(totals.values())

        _logger.info(
            'Bundle backfill batch cap reached (%s); the next run continues.',
            summary(),
        )
        return sum(totals.values())

    @api.model
    def _cc_textile_backfill_ctx(self):
        """Just enough context for the website-category helpers.

        Deliberately not ``_cc_textile_composer_new_build_ctx``: that one also
        gets-or-creates the Colour/Size attributes, and a category backfill has
        no business creating product attributes as a side effect.
        """
        return {
            'bundle_public_root': self.env.ref(
                'cc_textile_set_builder.cc_textile_bundle_public_category',
                raise_if_not_found=False,
            ),
            'set_public_root': self.env.ref(
                'cc_textile_set_builder.cc_textile_set_public_category',
                raise_if_not_found=False,
            ),
            'public_categ_cache': {},
        }

    # ------------------------------------------------------------------
    # Phases
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_backfill_sets(self, ctx):
        BundleTemplate = self.env['cc.textile.bundle.template']
        kits = self._cc_textile_backfill_batch('set', [
            ('kind', '=', 'set'),
            ('product_tmpl_id', '!=', False),
        ])
        if not kits:
            return 0
        # Touch the whole batch first so the ORM prefetches lines, variants,
        # templates and categories in one query each instead of per kit.
        kits.line_ids.product_id.product_tmpl_id.mapped('categ_id')
        index = self._cc_textile_backfill_template_index(ctx)
        lookup = self._cc_textile_lookup_template

        # Recordsets are immutable, so buckets collect ids and browse once.
        by_template = {}
        for kit in kits:
            template = kit.cc_textile_template_id or lookup(
                index, kit.company_id,
                kit.line_ids.product_id.product_tmpl_id.categ_id.ids,
            )
            key = template.id or False
            if key not in by_template:
                by_template[key] = (template, [])
            by_template[key][1].append(kit.id)

        for template, kit_ids in by_template.values():
            group = kits.browse(kit_ids)
            stamp = group.filtered(lambda k: k.cc_textile_template_id != template)
            if template and stamp:
                stamp.write({'cc_textile_template_id': template.id})
            self._cc_textile_backfill_apply_categs(
                group.product_tmpl_id,
                self.env['cc.textile.bundle.composer']._cc_textile_kit_public_categs(
                    template or BundleTemplate, ctx['set_public_root'],
                    cache=ctx['public_categ_cache'],
                ),
                ctx,
            )
        return len(kits)

    @api.model
    def _cc_textile_backfill_bundles(self, ctx):
        composer = self.env['cc.textile.bundle.composer']
        BundleTemplate = self.env['cc.textile.bundle.template']
        kits = self._cc_textile_backfill_batch('bundle', [
            ('kind', '=', 'bundle'),
            ('product_tmpl_id', '!=', False),
        ])
        if not kits:
            return 0
        # ``member_set_ids`` is computed with a search per bundle. One search
        # for the whole batch answers the same question.
        member_products = kits.line_ids.product_id
        template_by_product = {}
        if member_products:
            for set_kit in self.search([
                ('kind', '=', 'set'),
                ('product_id', 'in', member_products.ids),
                ('cc_textile_template_id', '!=', False),
            ]):
                template_by_product[set_kit.product_id.id] = set_kit.cc_textile_template_id

        # Bundles overwhelmingly share one template, so bucket them by the
        # template set and resolve/write each distinct combination once.
        by_templates = {}
        for kit in kits:
            templates = BundleTemplate.browse()
            for product_id in kit.line_ids.product_id.ids:
                templates |= template_by_product.get(product_id, BundleTemplate)
            key = frozenset(templates.ids)
            if key not in by_templates:
                by_templates[key] = (templates, [])
            by_templates[key][1].append(kit.id)

        for templates, kit_ids in by_templates.values():
            group = kits.browse(kit_ids)
            if len(templates) == 1:
                stamp = group.filtered(
                    lambda k: k.cc_textile_template_id != templates)
                if stamp:
                    stamp.write({'cc_textile_template_id': templates.id})
            derived = ctx['bundle_public_root']
            for template in templates:
                derived |= composer._cc_textile_kit_public_categs(
                    template, ctx['bundle_public_root'],
                    cache=ctx['public_categ_cache'],
                )
            self._cc_textile_backfill_apply_categs(
                group.product_tmpl_id, derived, ctx)
        return len(kits)

    @api.model
    def _cc_textile_backfill_apply_categs(self, templates, derived, ctx):
        """Apply one derived category set to many products, grouping writes.

        Same rule as the composer's ``_cc_textile_composer_apply_public_categs``
        -- manual categories survive, template-named children under the roots
        are refreshed -- but products landing on an identical result are
        written together, so a batch of look-alike kits costs one UPDATE
        instead of one per kit.
        """
        if not templates or not derived:
            return
        composer = self.env['cc.textile.bundle.composer']
        roots = composer._cc_textile_composer_public_roots(ctx)
        names = composer._cc_textile_composer_template_names(ctx)
        templates.mapped('public_categ_ids')  # single read for the batch
        buckets = {}
        for product in templates:
            current = product.public_categ_ids
            stale = current.filtered(
                lambda categ: categ.parent_id
                and categ.parent_id in roots
                and (categ.name or '').strip().lower() in names
            )
            target = (current - stale) | derived
            if set(current.ids) == set(target.ids):
                continue
            buckets.setdefault(frozenset(target.ids), []).append(product.id)
        for target_ids, product_ids in buckets.items():
            templates.browse(product_ids).write({
                'public_categ_ids': [Command.set(list(target_ids))],
            })

    @api.model
    def _cc_textile_backfill_pieces(self, ctx):
        """Tag garments with their role's website category.

        Scoped to the product categories that bundle templates actually use as
        roles, and to products that are not themselves kits -- so it reaches
        every Kurti/Bottom/Dupatta piece without touching unrelated stock.
        """
        composer = self.env['cc.textile.bundle.composer']
        if 'role_categs' not in ctx:
            role_categs = self.env['cc.textile.bundle.template.line'].search(
                []
            ).role_categ_id
            ctx['role_categs'] = role_categs - self._cc_textile_backfill_excluded_categs()
        if not ctx['role_categs']:
            return 0
        garments = self._cc_textile_backfill_batch('piece', [
            ('categ_id', 'in', ctx['role_categs'].ids),
            ('cc_textile_bundle_id', '=', False),
            ('cc_textile_set_id', '=', False),
            ('cc_textile_set_option_id', '=', False),
        ], model='product.template')
        if not garments:
            return 0
        # Every garment in a role gets the same category, so link it once for
        # the whole group rather than issuing a write per product.
        garments.mapped('public_categ_ids')  # single read for the batch
        by_role = {}
        for garment in garments:
            categ = garment.categ_id
            if categ.id not in by_role:
                by_role[categ.id] = (categ, [])
            by_role[categ.id][1].append(garment.id)
        for categ, garment_ids in by_role.values():
            role_public = composer._cc_textile_role_public_category(
                categ.name, cache=ctx['public_categ_cache'],
            )
            if not role_public:
                continue
            todo = garments.browse(garment_ids).filtered(
                lambda g: role_public not in g.public_categ_ids)
            if todo:
                todo.write({'public_categ_ids': [Command.link(role_public.id)]})
        return len(garments)

    @api.model
    def _cc_textile_backfill_excluded_categs(self):
        """Catch-all product categories a role must never stand for.

        A real role is a narrow category like Kurti or Dupatta. If a template
        line ever points at one of Odoo's defaults instead, walking it would
        tag most of the catalogue, so those are skipped outright.
        """
        categories = self.env['product.category']
        for xmlid in (
            'product.product_category_goods',
            'product.product_category_expenses',
            'product.product_category_services',
            'cc_textile_set_builder.cc_textile_set_product_category',
            'cc_textile_set_builder.cc_textile_bundle_product_category',
        ):
            category = self.env.ref(xmlid, raise_if_not_found=False)
            if category:
                categories |= category
        return categories

    # ------------------------------------------------------------------
    # Cursor bookkeeping
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_backfill_batch(self, phase, domain, model=None):
        """Next ``BATCH_SIZE`` records of a phase, advancing its cursor."""
        param = self.env['ir.config_parameter'].sudo()
        key = CURSOR_PARAM % phase
        cursor = int(param.get_param(key, 0) or 0)
        records = self.env[model or self._name].search(
            domain + [('id', '>', cursor)], order='id', limit=BATCH_SIZE,
        )
        if records:
            param.set_param(key, str(max(records.ids)))
        return records

    @api.model
    def _cc_textile_backfill_finish(self, done=0):
        """Switch the backfill off, whichever way is legal in this context.

        A running cron holds a row lock on its own record, so writing
        ``active = False`` from inside the job raises "This cron task is
        currently being executed". Odoo's channel for that is the progress
        record's ``deactivate`` flag, which the runner applies once the job
        returns. Called by hand (shell, tests, a server action) there is no
        lock and no progress record, so the plain write is both allowed and
        the only thing that has any effect.
        """
        if self.env.context.get('ir_cron_progress_id'):
            # ``_notify_progress``, not ``_commit_progress``: the latter also
            # commits, which is forbidden inside a test transaction and is not
            # needed here -- the cron runner commits once the job returns.
            self.env['ir.cron']._notify_progress(
                done=done, remaining=0, deactivate=True)
            return
        cron = self.env.ref(BACKFILL_CRON_XMLID, raise_if_not_found=False)
        if cron and cron.active:
            cron.active = False

    @api.model
    def _cc_textile_backfill_restart(self, phases=None):
        """Rewind cursors and re-arm the cron (for a manual or partial re-run).

        ``phases`` limits the rewind to the named phases; the others keep
        their cursors at the end position, so their next batch comes up empty
        at the cost of one search each. Every phase is idempotent, so a full
        rewind is never wrong -- just wasteful.
        """
        param = self.env['ir.config_parameter'].sudo()
        for phase, _runner in self._cc_textile_backfill_phases():
            if phases is None or phase in phases:
                param.set_param(CURSOR_PARAM % phase, '0')
        cron = self.env.ref(BACKFILL_CRON_XMLID, raise_if_not_found=False)
        if cron:
            cron.active = True
        return True
