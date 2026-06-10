import base64
from urllib.parse import quote_plus

from psycopg2.errors import LockNotAvailable

from odoo import _
from odoo.exceptions import UserError, ValidationError
from odoo.http import request, route
from odoo.tools import SQL

from odoo.addons.website_sale.controllers.main import WebsiteSale


class WebsiteSaleOrderNow(WebsiteSale):

    @route("/shop/order/confirm", type="http", auth="public", website=True, sitemap=False, methods=["POST"])
    def cc_textile_order_now_confirm(self, **post):
        if not request.website.cc_textile_order_without_payment:
            return request.redirect("/shop/payment")

        order_sudo = request.cart
        if not order_sudo:
            return request.redirect(self._get_shop_path())

        if order_sudo.state != "draft":
            request.website.sale_reset()
            return request.redirect("/shop/confirmation")

        if redirection := self._check_cart_and_addresses(order_sudo):
            return redirection

        if redirection := self._cc_textile_ensure_tax_identity(order_sudo, post):
            return redirection

        errors = self._get_shop_payment_errors(order_sudo)
        if errors:
            first_error = errors[0]
            raise ValidationError(f"{first_error[0]}\n{first_error[1]}")

        try:
            request.env.cr.execute(
                SQL("SELECT 1 FROM sale_order WHERE id = %s FOR NO KEY UPDATE NOWAIT", order_sudo.id)
            )
        except LockNotAvailable:
            raise UserError(_("Your order is already being processed. Please refresh the page."))

        order_sudo._recompute_cart()
        order_sudo._check_cart_is_ready_to_be_paid()
        order_sudo._portal_ensure_token()
        order_sudo._cc_textile_mark_order_now_pending()
        order_sudo._cc_textile_send_order_now_pending_email()
        order_sudo._cc_textile_notify_order_now_users()

        request.session["sale_last_order_id"] = order_sudo.id
        request.website._cc_textile_clear_order_now_cart_session()
        return request.redirect("/shop/confirmation")

    def _cc_textile_ensure_tax_identity(self, order_sudo, post):
        """Block order confirmation until the customer has a GST or PAN on file.

        When neither exists yet, save the PAN number and card photo submitted
        with the Order Now form. Returns a redirection back to the confirm page
        with an error message when the submitted data is invalid, None when the
        order may proceed.
        """
        partner_sudo = order_sudo.partner_id.sudo()
        if partner_sudo._cc_textile_get_tax_identity():
            return None

        pan_file = post.get("cc_textile_pan_image")
        pan_image_b64 = False
        if pan_file is not None and hasattr(pan_file, "read"):
            file_content = pan_file.read()
            pan_image_b64 = base64.b64encode(file_content) if file_content else False

        try:
            partner_sudo._cc_textile_set_pan(post.get("cc_textile_pan_number"), pan_image_b64)
        except ValidationError as error:
            return request.redirect(
                "/shop/payment?cc_textile_pan_error=%s" % quote_plus(str(error))
            )
        return None
