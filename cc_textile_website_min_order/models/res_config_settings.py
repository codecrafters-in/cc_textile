from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_min_order_amount = fields.Float(
        related="website_id.cc_textile_min_order_amount",
        readonly=False,
    )
