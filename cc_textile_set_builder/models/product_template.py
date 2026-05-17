from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    cc_textile_set_id = fields.Many2one(
        'cc.textile.set',
        string='Textile Set',
        copy=False,
        index=True,
        ondelete='restrict',
        help='Set record that generated this public combo product.',
    )
    cc_textile_set_option_id = fields.Many2one(
        'cc.textile.set.option',
        string='Textile Set Option',
        copy=False,
        index=True,
        ondelete='restrict',
        help='Set option record that generated this kit product.',
    )
    cc_textile_bundle_id = fields.Many2one(
        'cc.textile.bundle',
        string='Textile Bundle',
        copy=False,
        index=True,
        ondelete='restrict',
        help='Bundle record that generated this kit product.',
    )
    cc_textile_show_kit_forecast = fields.Boolean(
        compute='_compute_cc_textile_kit_forecast',
    )
    cc_textile_sellable_qty = fields.Float(
        string='Sellable Quantity',
        compute='_compute_cc_textile_kit_forecast',
        digits='Product Unit',
        help='Unreserved kit quantity available to sell now.',
    )

    @api.depends(
        'cc_textile_set_option_id',
        'cc_textile_bundle_id',
        'is_storable',
        'product_variant_count',
        'qty_available',
        'product_variant_ids.free_qty',
    )
    def _compute_cc_textile_kit_forecast(self):
        for template in self:
            show_forecast = bool(
                template.is_storable
                and template.product_variant_count <= 1
                and (template.cc_textile_set_option_id or template.cc_textile_bundle_id)
            )
            template.cc_textile_show_kit_forecast = show_forecast
            template.cc_textile_sellable_qty = template.product_variant_id.free_qty if show_forecast else 0.0

    def action_open_textile_set_builder(self):
        if any(template.type == 'combo' for template in self):
            raise UserError(_('Combo products cannot be used as textile set components.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Build Textile Set'),
            'res_model': 'cc.textile.set.build.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_product_tmpl_ids': self.ids,
                'active_model': 'product.template',
                'active_ids': self.ids,
            },
        }

    def action_open_textile_bundle_builder(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Build Textile Bundle'),
            'res_model': 'cc.textile.bundle.build.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_product_tmpl_ids': self.ids,
                'active_model': 'product.template',
                'active_ids': self.ids,
            },
        }


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def action_open_textile_bundle_builder(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Build Textile Bundle'),
            'res_model': 'cc.textile.bundle.build.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_product_ids': self.ids,
                'active_model': 'product.product',
                'active_ids': self.ids,
            },
        }
