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


class CcTextileBundle(models.Model):
    _inherit = 'cc.textile.bundle'

    # ------------------------------------------------------------------
    # Template inference
    # ------------------------------------------------------------------

    def _cc_textile_infer_bundle_template(self):
        """Guess which bundle template a pre-existing set kit was built from.

        Kits created before the builder recorded ``cc_textile_template_id``
        still carry the answer implicitly: every component's product category
        *is* its role, so the set of roles identifies the template. Returns an
        empty recordset when nothing matches or when several templates share
        the same roles -- the caller then falls back to the bare ``Sets`` root
        rather than guessing.
        """
        self.ensure_one()
        role_ids = set(self.line_ids.product_id.product_tmpl_id.categ_id.ids)
        Template = self.env['cc.textile.bundle.template']
        if not role_ids:
            return Template
        candidates = Template.search([
            ('company_id', 'in', [False, self.company_id.id]),
        ]).filtered(
            lambda tpl: tpl.line_ids and set(tpl.line_ids.role_categ_id.ids) == role_ids
        )
        return candidates if len(candidates) == 1 else Template

    # ------------------------------------------------------------------
    # Cron entry point
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_cron_backfill_website_categories(self):
        """One-shot backfill of website categories on records built earlier.

        Phases run in order -- sets, then bundles, then loose pieces -- because
        a bundle's template children are derived from the templates its member
        sets were just given. Each run handles one batch per phase and the cron
        disables itself once every phase is exhausted.

        Only ``public_categ_ids`` and ``cc_textile_template_id`` are written.
        Nothing is published, renamed, repriced or restocked: publishing is a
        risk only on *create* (see ``_cc_textile_create_kit``), and this is all
        writes to existing records.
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

        done = self._cc_textile_backfill_sets(ctx)
        if not done:
            done = self._cc_textile_backfill_bundles(ctx)
        if not done:
            done = self._cc_textile_backfill_pieces(ctx)
        if not done:
            self._cc_textile_backfill_finish()
            _logger.info('Website category backfill complete; cron disabled.')
        return done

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
        composer = self.env['cc.textile.bundle.composer']
        kits = self._cc_textile_backfill_batch('set', [
            ('kind', '=', 'set'),
            ('product_tmpl_id', '!=', False),
        ])
        for kit in kits:
            template = kit.cc_textile_template_id or kit._cc_textile_infer_bundle_template()
            if template and kit.cc_textile_template_id != template:
                kit.cc_textile_template_id = template.id
            composer._cc_textile_composer_apply_public_categs(
                kit.product_tmpl_id,
                composer._cc_textile_kit_public_categs(
                    template, ctx['set_public_root'], cache=ctx['public_categ_cache'],
                ),
                ctx,
            )
        return len(kits)

    @api.model
    def _cc_textile_backfill_bundles(self, ctx):
        composer = self.env['cc.textile.bundle.composer']
        kits = self._cc_textile_backfill_batch('bundle', [
            ('kind', '=', 'bundle'),
            ('product_tmpl_id', '!=', False),
        ])
        for kit in kits:
            templates = kit.member_set_ids.cc_textile_template_id
            if len(templates) == 1 and kit.cc_textile_template_id != templates:
                kit.cc_textile_template_id = templates.id
            derived = ctx['bundle_public_root']
            for template in templates:
                derived |= composer._cc_textile_kit_public_categs(
                    template, ctx['bundle_public_root'], cache=ctx['public_categ_cache'],
                )
            composer._cc_textile_composer_apply_public_categs(
                kit.product_tmpl_id, derived, ctx
            )
        return len(kits)

    @api.model
    def _cc_textile_backfill_pieces(self, ctx):
        """Tag garments with their role's website category.

        Scoped to the product categories that bundle templates actually use as
        roles, and to products that are not themselves kits -- so it reaches
        every Kurti/Bottom/Dupatta piece without touching unrelated stock.
        """
        composer = self.env['cc.textile.bundle.composer']
        role_categs = self.env['cc.textile.bundle.template.line'].search(
            []
        ).role_categ_id
        role_categs -= self._cc_textile_backfill_excluded_categs()
        if not role_categs:
            return 0
        garments = self._cc_textile_backfill_batch('piece', [
            ('categ_id', 'in', role_categs.ids),
            ('cc_textile_bundle_id', '=', False),
            ('cc_textile_set_id', '=', False),
            ('cc_textile_set_option_id', '=', False),
        ], model='product.template')
        for garment in garments:
            role_public = composer._cc_textile_role_public_category(
                garment.categ_id.name, cache=ctx['public_categ_cache'],
            )
            if role_public and role_public not in garment.public_categ_ids:
                garment.public_categ_ids = [Command.link(role_public.id)]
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
    def _cc_textile_backfill_finish(self):
        cron = self.env.ref(BACKFILL_CRON_XMLID, raise_if_not_found=False)
        if cron and cron.active:
            cron.active = False

    @api.model
    def _cc_textile_backfill_restart(self):
        """Rewind every cursor and re-arm the cron (for a manual re-run)."""
        param = self.env['ir.config_parameter'].sudo()
        for phase in ('set', 'bundle', 'piece'):
            param.set_param(CURSOR_PARAM % phase, '0')
        cron = self.env.ref(BACKFILL_CRON_XMLID, raise_if_not_found=False)
        if cron:
            cron.active = True
        return True
