from odoo import _, fields, models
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
