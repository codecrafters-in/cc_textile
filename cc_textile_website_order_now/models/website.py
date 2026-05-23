from odoo import fields, models


class Website(models.Model):
    _inherit = "website"

    cc_textile_order_without_payment = fields.Boolean(
        string="Order without Payment",
        help="Let website customers confirm sale orders without selecting an online payment provider.",
    )
    cc_textile_order_notification_user_ids = fields.Many2many(
        "res.users",
        "cc_textile_website_order_now_user_rel",
        "website_id",
        "user_id",
        string="Order Now Notification Users",
        domain=[("share", "=", False)],
        help="Internal users notified when a website order is submitted without online payment.",
    )
