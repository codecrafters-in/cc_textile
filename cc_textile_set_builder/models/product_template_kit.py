from odoo import _, api, fields, models


class ProductTemplate(models.Model):
    """Kit awareness on the product page.

    A bundle, a set and a plain garment are all ``product.template`` rows, so
    the form gives no hint which one you are looking at or how they relate. These
    fields expose the ``cc.textile.bundle`` graph directly on the product:
    downwards (what is inside this bundle / set) and upwards (which bundles use
    this set), so the whole chain is walkable from any product form.
    """

    _inherit = 'product.template'

    cc_textile_kit_kind = fields.Selection(
        related='cc_textile_bundle_id.kind',
        string='Kit Type',
        readonly=True,
    )
    cc_textile_is_kit = fields.Boolean(
        compute='_compute_cc_textile_kit_nav',
        string='Is a Kit',
    )
    cc_textile_kit_line_ids = fields.One2many(
        related='cc_textile_bundle_id.line_ids',
        string='Kit Contents',
        readonly=True,
    )
    cc_textile_member_set_count = fields.Integer(compute='_compute_cc_textile_kit_nav')
    cc_textile_parent_bundle_ids = fields.Many2many(
        'cc.textile.bundle',
        string='Used in Bundles',
        compute='_compute_cc_textile_kit_nav',
    )
    cc_textile_parent_bundle_count = fields.Integer(compute='_compute_cc_textile_kit_nav')
    cc_textile_extra_image_count = fields.Integer(
        compute='_compute_cc_textile_extra_image_count',
        string='Extra Images',
    )

    @api.depends('cc_textile_bundle_id', 'cc_textile_bundle_id.kind',
                 'cc_textile_bundle_id.member_set_count', 'product_variant_ids')
    def _compute_cc_textile_kit_nav(self):
        Bundle = self.env['cc.textile.bundle']
        # One search for the whole recordset: a set is "used in" a bundle when a
        # bundle line points at one of its variants.
        variant_ids = self.product_variant_ids.ids
        parents_by_variant = {}
        if variant_ids:
            lines = self.env['cc.textile.bundle.line'].search([
                ('product_id', 'in', variant_ids),
                ('bundle_id.kind', '=', 'bundle'),
            ])
            for line in lines:
                parents_by_variant.setdefault(line.product_id.id, Bundle)
                parents_by_variant[line.product_id.id] |= line.bundle_id

        for template in self:
            kit = template.cc_textile_bundle_id
            template.cc_textile_is_kit = bool(kit)
            template.cc_textile_member_set_count = kit.member_set_count if kit else 0
            parents = Bundle
            for variant in template.product_variant_ids:
                parents |= parents_by_variant.get(variant.id, Bundle)
            template.cc_textile_parent_bundle_ids = parents
            template.cc_textile_parent_bundle_count = len(parents)

    @api.depends('product_template_image_ids')
    def _compute_cc_textile_extra_image_count(self):
        for template in self:
            template.cc_textile_extra_image_count = len(template.product_template_image_ids)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------
    def _cc_textile_product_action(self, templates, name):
        """A product list/form action for the given templates."""
        action = {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': 'product.template',
            'target': 'current',
        }
        if len(templates) == 1:
            action.update(res_id=templates.id, view_mode='form', views=[[False, 'form']])
        else:
            action.update(
                domain=[('id', 'in', templates.ids)],
                view_mode='list,form',
                views=[[False, 'list'], [False, 'form']],
            )
        return action

    def action_cc_textile_open_member_sets(self):
        """The set products inside this bundle."""
        self.ensure_one()
        templates = self.cc_textile_bundle_id.member_set_ids.product_tmpl_id
        if not templates:
            return False
        return self._cc_textile_product_action(templates, _('Sets in %s', self.display_name))

    def action_cc_textile_open_parent_bundles(self):
        """The bundles this set belongs to."""
        self.ensure_one()
        templates = self.cc_textile_parent_bundle_ids.product_tmpl_id
        if not templates:
            return False
        return self._cc_textile_product_action(templates, _('Bundles using %s', self.display_name))

    def action_cc_textile_open_kit_components(self):
        """Everything one level down: the sets of a bundle, the garments of a set."""
        self.ensure_one()
        variants = self.cc_textile_bundle_id.line_ids.product_id
        if not variants:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': _('Inside %s', self.display_name),
            'res_model': 'product.product',
            'domain': [('id', 'in', variants.ids)],
            'view_mode': 'list,form',
            'views': [[False, 'list'], [False, 'form']],
            'target': 'current',
        }


class CcTextileBundleLine(models.Model):
    """Row-level navigation so a kit's contents are clickable."""

    _inherit = 'cc.textile.bundle.line'

    cc_textile_child_kind = fields.Selection(
        [('bundle', 'Bundle'), ('set', 'Set')],
        string='Component Type',
        compute='_compute_cc_textile_child_kind',
        help="Set when this component is itself a kit, so a bundle's contents "
             "show which rows can be opened as sets.",
    )

    @api.depends('product_id')
    def _compute_cc_textile_child_kind(self):
        for line in self:
            line.cc_textile_child_kind = line.product_id.product_tmpl_id.cc_textile_bundle_id.kind or False

    def action_cc_textile_open_product(self):
        """Open this component's own product page — the bundle -> set -> garment walk."""
        self.ensure_one()
        template = self.product_id.product_tmpl_id
        if not template:
            return False
        return {
            'type': 'ir.actions.act_window',
            'name': template.display_name,
            'res_model': 'product.template',
            'res_id': template.id,
            'view_mode': 'form',
            'views': [[False, 'form']],
            'target': 'current',
        }


class ProductImage(models.Model):
    """Cover promotion for the extra gallery images.

    The gallery order is `sequence`, and Odoo's cover lives in a different field
    (`image_1920` on the product), so there is no way to say "this one is the
    cover" from the list. Swapping keeps the outgoing cover in the gallery
    instead of discarding it.
    """

    _inherit = 'product.image'

    def action_cc_textile_make_cover(self):
        self.ensure_one()
        if not self.image_1920:
            return False
        owner = self.product_variant_id or self.product_tmpl_id
        if not owner:
            return False
        previous = owner.image_1920
        owner.image_1920 = self.image_1920
        # Hand the old cover to this row so nothing is lost, and keep it first.
        self.image_1920 = previous
        if previous:
            self.name = _('Previous cover')
        else:
            self.unlink()
        return True
