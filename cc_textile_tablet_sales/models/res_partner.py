from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    is_transport = fields.Boolean(string="Transport Partner", default=False)
