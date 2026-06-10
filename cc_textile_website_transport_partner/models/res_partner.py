from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    cc_textile_transport_partner_name = fields.Char(
        string='Transport Partner Name',
        help='Last transport partner name used on a website order; '
             'prefilled at the next checkout.',
    )
