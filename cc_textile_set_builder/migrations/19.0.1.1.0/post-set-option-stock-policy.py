from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    options = env['cc.textile.set.option'].search([('product_tmpl_id', '!=', False)])
    templates = options.product_tmpl_id.exists()
    if templates:
        templates.write({
            'type': 'consu',
            'is_storable': True,
            'allow_out_of_stock_order': False,
        })
