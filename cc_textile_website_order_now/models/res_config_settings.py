from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_order_without_payment = fields.Boolean(
        related="website_id.cc_textile_order_without_payment",
        readonly=False,
    )
    cc_textile_order_notification_user_ids = fields.Many2many(
        related="website_id.cc_textile_order_notification_user_ids",
        domain=[("share", "=", False)],
        readonly=False,
    )
