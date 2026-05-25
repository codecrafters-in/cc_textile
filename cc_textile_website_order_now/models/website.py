from odoo import fields, models
from odoo.http import request

from odoo.addons.website_sale.models.website import CART_SESSION_CACHE_KEY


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

    def _cc_textile_is_pending_order_now_cart(self, order_sudo):
        self.ensure_one()
        return bool(
            order_sudo
            and order_sudo.website_id == self
            and order_sudo.state in ("draft", "sent")
            and order_sudo.cc_textile_order_now_requires_approval
            and order_sudo.cc_textile_order_now_approval_state == "pending"
        )

    def _cc_textile_clear_order_now_cart_session(self):
        self.ensure_one()
        self.sale_reset()
        request.session[CART_SESSION_CACHE_KEY] = False
        request.session["website_sale_cart_quantity"] = 0
        request.cart = self.env["sale.order"]

    def _get_and_cache_current_cart(self):
        sale_order_sudo = super()._get_and_cache_current_cart()
        if self._cc_textile_is_pending_order_now_cart(sale_order_sudo):
            self._cc_textile_clear_order_now_cart_session()
            return self.env["sale.order"]
        return sale_order_sudo
