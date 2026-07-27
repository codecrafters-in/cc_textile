from odoo import http
from odoo.http import request

from odoo.addons.cc_textile_website_order_now.controllers.main import WebsiteSaleOrderNow


class WebsiteSaleTransportPartner(WebsiteSaleOrderNow):

    @http.route()  # bare re-decoration inherits the parent route unchanged
    def cc_textile_order_now_confirm(self, **post):
        # Persist before super so the typed name survives the PAN-error
        # redirect back to /shop/payment and is re-prefilled there.
        if request.website.cc_textile_order_without_payment:
            order_sudo = request.cart
            if order_sudo and order_sudo.state == "draft":
                self._cc_textile_save_transport_partner(order_sudo, post)
        return super().cc_textile_order_now_confirm(**post)

    def _cc_textile_save_transport_partner(self, order_sudo, post):
        """Save the transport partner name on the order and, when non-empty,
        on the commercial partner so the next checkout prefils the latest one.
        A blank submit keeps the partner's previously saved name.
        """
        name = (post.get("cc_textile_transport_partner_name") or "").strip()
        order_sudo.cc_textile_transport_partner_name = name
        if name:
            order_sudo.partner_id.commercial_partner_id.sudo().write({
                "cc_textile_transport_partner_name": name,
            })
