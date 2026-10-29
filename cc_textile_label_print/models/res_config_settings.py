from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_label_price_code = fields.Char(
        related="company_id.cc_textile_label_price_code", readonly=False,
    )
    cc_textile_label_title = fields.Char(
        related="company_id.cc_textile_label_title", readonly=False,
    )
    cc_textile_label_cost_prefix = fields.Char(
        related="company_id.cc_textile_label_cost_prefix", readonly=False,
    )
