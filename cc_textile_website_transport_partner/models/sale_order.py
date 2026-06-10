from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    cc_textile_transport_partner_name = fields.Char(
        string='Transport Partner Name',
        copy=False,
        help='Transport partner name typed by the customer during website checkout.',
    )
