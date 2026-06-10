from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.website_sale.tests.common import MockRequest, WebsiteSaleCommon
from odoo.addons.cc_textile_website_order_now.tests.test_tax_identity import PAN_IMAGE, VALID_PAN
from odoo.addons.cc_textile_website_transport_partner.controllers.main import (
    WebsiteSaleTransportPartner,
)


@tagged("post_install", "-at_install", "cc_textile_website_transport_partner")
class TestWebsiteTransportPartner(WebsiteSaleCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.controller = WebsiteSaleTransportPartner()
        cls.website.cc_textile_order_without_payment = True
        cls.free_delivery.write({"website_published": True})
        cls.transport_product = cls.env["product.product"].create({
            "name": "Transport Test Product",
            "sale_ok": True,
            "website_published": True,
            "lst_price": 100.0,
        })
        cls.transport_customer = cls.env["res.partner"].create({
            "name": "Transport Test Customer",
            "email": "transport-customer@example.com",
            "phone": "+1 555 987 6543",
            "street": "215 Vine St",
            "city": "Scranton",
            "zip": "18503",
            "country_id": cls.env.ref("base.us").id,
            "state_id": cls.env.ref("base.state_us_39").id,
        })
        cls.transport_customer._cc_textile_set_pan(VALID_PAN, PAN_IMAGE)

    def _create_order(self):
        return self.env["sale.order"].create({
            "partner_id": self.transport_customer.id,
            "partner_invoice_id": self.transport_customer.id,
            "partner_shipping_id": self.transport_customer.id,
            "website_id": self.website.id,
            "carrier_id": self.free_delivery.id,
            "order_line": [Command.create({
                "product_id": self.transport_product.id,
                "product_uom_qty": 1.0,
            })],
        })

    def _confirm_order_now(self, order, **post):
        with MockRequest(self.env, website=self.website, sale_order_id=order.id) as req:
            req.cart = order
            response = self.controller.cc_textile_order_now_confirm(**post)
        return response

    def test_confirm_saves_name_on_order_and_partner(self):
        order = self._create_order()
        self._confirm_order_now(order, cc_textile_transport_partner_name="  VRL Logistics ")
        self.assertEqual(order.cc_textile_transport_partner_name, "VRL Logistics")
        self.assertEqual(
            self.transport_customer.commercial_partner_id.cc_textile_transport_partner_name,
            "VRL Logistics",
        )

    def test_blank_submit_keeps_partner_name(self):
        self.transport_customer.cc_textile_transport_partner_name = "Old Transport"
        order = self._create_order()
        self._confirm_order_now(order, cc_textile_transport_partner_name="   ")
        self.assertFalse(order.cc_textile_transport_partner_name)
        self.assertEqual(
            self.transport_customer.cc_textile_transport_partner_name,
            "Old Transport",
        )

    def test_new_name_overwrites_partner_name(self):
        self.transport_customer.cc_textile_transport_partner_name = "Old Transport"
        order = self._create_order()
        self._confirm_order_now(order, cc_textile_transport_partner_name="New Transport")
        self.assertEqual(order.cc_textile_transport_partner_name, "New Transport")
        self.assertEqual(
            self.transport_customer.cc_textile_transport_partner_name,
            "New Transport",
        )
