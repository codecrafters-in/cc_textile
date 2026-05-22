from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_small_bills_enabled = fields.Boolean(
        string="Small Bills Register",
        config_parameter="cc_textile_small_bills.enabled",
    )
