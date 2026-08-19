import json

from odoo import api, fields, models
from odoo.fields import Command

from odoo.addons.cc_textile_set_builder.models.cc_textile_bundle import COLOUR_ATTRIBUTE_RE

from .cc_textile_design_family import (
    KIND_HEADINGS,
    MAX_WEBSITE_MEMBERS,
    MIN_WEBSITE_MEMBERS,
)


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    cc_textile_design_member_ids = fields.One2many(
        'cc.textile.design.member', 'product_tmpl_id',
    )
    cc_textile_design_family_id = fields.Many2one(
        'cc.textile.design.family',
        string='Design Group',
        compute='_compute_cc_textile_design_family_id',
        store=True,
    )
    # The one editable surface. It is the *group's* lines, so adding a product
    # here adds it for every other product in the group at the same time --
    # that is the whole reciprocity, with no mirrored writes to keep in sync.
    cc_textile_design_ids = fields.One2many(
        related='cc_textile_design_family_id.member_ids',
        string='Same Design',
        readonly=False,
    )

    # One card per design in the shop grid, the search and every dynamic
    # snippet -- see website.sale_product_domain() and the snippet filter in
    # this module. Stored and indexed on purpose: it is read as a plain WHERE
    # clause, so LIMIT stays exact and nothing has to be over-fetched and
    # thrown away. Always True for a product that is in no design group.
    cc_textile_design_is_cover = fields.Boolean(
        string='Design Cover',
        compute='_compute_cc_textile_design_is_cover',
        store=True,
        index=True,
        help='Whether this product is the one shown for its design in the '
             'shop and in homepage snippets. Its colour/size siblings are '
             'hidden from those lists and reached from the row on its page. '
             'The first product in the Same Design list wins; a product in no '
             'design group always shows.',
    )

    @api.depends('cc_textile_design_member_ids.family_id')
    def _compute_cc_textile_design_family_id(self):
        for template in self:
            template.cc_textile_design_family_id = \
                template.cc_textile_design_member_ids[:1].family_id

    @api.depends(
        'cc_textile_design_family_id',
        'cc_textile_design_family_id.member_ids.sequence',
        'cc_textile_design_family_id.member_ids.product_tmpl_id',
        'cc_textile_design_family_id.member_ids.product_tmpl_id.active',
        'cc_textile_design_family_id.member_ids.product_tmpl_id.is_published',
    )
    def _compute_cc_textile_design_is_cover(self):
        # Reaching the group's members through the *family* rather than through
        # this product's own member lines is what makes the whole group flip
        # together: linking, reordering or unpublishing any sibling recomputes
        # every product in the group, not just the one that was edited.
        for template in self:
            family = template.cc_textile_design_family_id
            template.cc_textile_design_is_cover = (
                family.sudo()._cc_textile_cover_product() == template
                if family else True
            )

    def action_cc_textile_link_design(self):
        """Start a group on this product so the list below becomes editable."""
        self.ensure_one()
        if not self.cc_textile_design_family_id:
            self.env['cc.textile.design.family'].create({
                'member_ids': [Command.create({'product_tmpl_id': self.id})],
            })
        return True

    # ------------------------------------------------------------------
    # Auto-fill
    # ------------------------------------------------------------------

    def _cc_textile_design_attribute_values(self):
        """``{attribute: value}`` describing this template.

        Mirrors ``cc.textile.bundle._cc_textile_line_attribute_values`` but for
        a template: a garment exposes its attributes directly, a set option kit
        carries them in ``option_key``, and a bundle/set kit only through the
        garments inside it.
        """
        self.ensure_one()
        template = self.sudo()

        # Lines pinning exactly one value. A line with several values is
        # skipped: a template with both Pink and Rust variants is not "a
        # colour", and Odoo's own variant selector already covers it.
        values = {
            line.attribute_id: line.value_ids
            for line in template.valid_product_template_attribute_line_ids
            if len(line.value_ids) == 1
        }
        if values:
            return values

        option = template.cc_textile_set_option_id
        if option:
            try:
                option_key = json.loads(option.option_key or '{}')
            except ValueError:
                option_key = {}
            value_ids = [int(value_id) for value_id in option_key.values() if value_id]
            attribute_values = self.env['product.attribute.value'].browse(value_ids).exists()
            if attribute_values:
                return {value.attribute_id: value for value in attribute_values}

        bundle = template.cc_textile_bundle_id
        return bundle._cc_textile_kit_attribute_values() if bundle else {}

    @api.model
    def _cc_textile_design_matches(self, attribute, kind):
        if kind == 'colour':
            return bool(
                attribute.display_type == 'color'
                or COLOUR_ATTRIBUTE_RE.search(attribute.name or '')
            )
        if kind == 'size':
            return 'size' in (attribute.name or '').lower()
        return False

    def _cc_textile_design_auto_value(self, kind):
        """``(value, colour)`` for this template in a row of ``kind``.

        The colour is only filled from a colour attribute: a size has none, and
        guessing one would put a meaningless dot on the page.
        """
        self.ensure_one()
        value = next(
            (
                attribute_value
                for attribute, attribute_value in self._cc_textile_design_attribute_values().items()
                if self._cc_textile_design_matches(attribute, kind)
            ),
            False,
        )
        if not value:
            return ('', '')
        swatch = ''
        if self._cc_textile_design_matches(value.attribute_id, 'colour'):
            swatch = self.env['cc.textile.bundle']._cc_textile_attribute_value_swatch(value)
        return (value.name or '', swatch)

    # ------------------------------------------------------------------
    # Website
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_design_visible(self, templates):
        """Templates the current visitor can actually open.

        Deliberately the same predicate the ``/shop/<product>`` 404 gate uses,
        so the row and the gate can never disagree and leave a dead thumbnail.
        """
        website = self.env['website'].get_current_website()
        candidates = templates.sudo().filtered(
            lambda tmpl: tmpl.active
            and tmpl.website_published
            and tmpl.company_id.id in (False, website.company_id.id)
        )
        return candidates.filtered(
            lambda tmpl: tmpl._cc_textile_is_visible_for_current_website_customer()
        ) if candidates else candidates

    @api.model
    def _cc_textile_design_image_holders(self, templates):
        """``{template id: record whose image_1920 represents it}``.

        Many textile products carry no main image but do carry eCommerce
        media, so fall back to the first extra image before giving up and
        letting the colour dot show.
        """
        templates = templates.sudo()
        templates.mapped('product_template_image_ids')  # one prefetch for the batch
        return {
            template.id: template if template.image_128
            else (template.product_template_image_ids.filtered('image_128')[:1] or False)
            for template in templates
        }

    def _cc_textile_get_design_family_rows(self):
        """Sibling rows ("Colour", "Size") for the website product page.

        Follows ``cc.textile.set._cc_textile_get_website_selector_data``: the
        server builds the payload, the template only renders it.

        Two things to know before changing this:

        * It carries no price of any kind, which is what makes the row safe for
          website agents by construction. There is a test asserting that.
        * ``image_holder`` is a recordset, so the payload is **not** JSON
          serialisable and must never be piped through ``json.dumps``. That is
          deliberate: the row is plain ``<a href>`` navigation needing no JS
          state, and holding the record lets the template use ``t-field`` with
          the image widget -- which builds a ``/web/image`` URL without ever
          reading the binary, and lets the watermark bridge swap the widget.
        """
        self.ensure_one()
        template = self.sudo()
        # Sorted explicitly: _order only applies when the o2m is read from the
        # database, and a sequence written earlier in the same transaction
        # would otherwise render in the old order.
        members = template.cc_textile_design_family_id.member_ids.sorted('sequence')
        if not members:
            return []
        # Force-include the product being viewed: an internal user previewing
        # an unpublished product still gets the row.
        visible = self._cc_textile_design_visible(members.product_tmpl_id) | template
        holders = self._cc_textile_design_image_holders(visible)

        rows = []
        for kind, heading in KIND_HEADINGS.items():
            entries = []
            current_label = ''
            for member in members.filtered(lambda line: line.kind == kind):
                product = member.product_tmpl_id
                if product not in visible:
                    continue
                is_current = product.id == template.id
                if is_current:
                    current_label = member.value_label or ''
                entries.append({
                    'product_tmpl_id': product.id,
                    'image_holder': holders.get(product.id),
                    'name': product.name,
                    'label': member.value_label or '',
                    'swatch': member.value_swatch or '',
                    'url': product.website_url,
                    'is_current': is_current,
                })
                if len(entries) >= MAX_WEBSITE_MEMBERS:
                    break
            if len(entries) < MIN_WEBSITE_MEMBERS:
                continue
            if not any(entry['is_current'] for entry in entries):
                continue
            rows.append({
                'kind': kind,
                'heading': heading,
                'current_label': current_label,
                'members': entries,
            })
        return rows
