from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.website_sale.tests.common import MockRequest, WebsiteSaleCommon
from odoo.addons.cc_textile_website_order_now.controllers.main import WebsiteSaleOrderNow


@tagged("post_install", "-at_install", "cc_textile_website_order_now")
class TestWebsiteOrderNow(WebsiteSaleCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.controller = WebsiteSaleOrderNow()
        cls.website.cc_textile_order_without_payment = True
        cls.notification_user = new_test_user(
            cls.env,
            login="cc_textile_order_now_reviewer",
            groups="base.group_user,mail.group_mail_notification_type_inbox",
        )
        cls.website.cc_textile_order_notification_user_ids = cls.notification_user
        cls.free_delivery.write({"website_published": True})
        cls.order_partner = cls.env["res.partner"].create({
            "name": "Order Now Customer",
            "email": "order-now-customer@example.com",
            "phone": "+1 555 123 4567",
            "street": "215 Vine St",
            "city": "Scranton",
            "zip": "18503",
            "country_id": cls.env.ref("base.us").id,
            "state_id": cls.env.ref("base.state_us_39").id,
        })

    @classmethod
    def _create_order_now_product(cls, name="Order Now Product", qty=5.0, price=100.0):
        product = cls.env["product.product"].create({
            "name": name,
            "sale_ok": True,
            "is_storable": True,
            "website_published": True,
            "allow_out_of_stock_order": False,
            "lst_price": price,
        })
        cls.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": product.id,
            "inventory_quantity": qty,
            "location_id": cls.env.user._get_default_warehouse_id().lot_stock_id.id,
        }).action_apply_inventory()
        return product

    def _create_order(self, product, qty=1.0):
        return self.env["sale.order"].create({
            "partner_id": self.order_partner.id,
            "partner_invoice_id": self.order_partner.id,
            "partner_shipping_id": self.order_partner.id,
            "website_id": self.website.id,
            "carrier_id": self.free_delivery.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": qty,
            })],
        })

    def test_order_now_confirms_order_reserves_stock_and_notifies_user(self):
        product = self._create_order_now_product(qty=3.0)
        order = self._create_order(product, qty=2.0)

        with MockRequest(self.env, website=self.website, sale_order_id=order.id) as req:
            req.cart = order
            response = self.controller.cc_textile_order_now_confirm()

        self.assertEqual(response.location, "/shop/confirmation")
        self.assertEqual(order.state, "sale")
        self.assertTrue(order.picking_ids)
        self.assertTrue(order.picking_ids.move_ids.quantity)
        activity = self.env["mail.activity"].search([
            ("res_model", "=", "sale.order"),
            ("res_id", "=", order.id),
            ("user_id", "=", self.notification_user.id),
        ])
        self.assertTrue(activity)
        self.assertEqual(req.session.get("sale_last_order_id"), order.id)

    def test_order_now_route_is_disabled_when_setting_is_off(self):
        product = self._create_order_now_product("Standard Payment Product", qty=1.0)
        order = self._create_order(product)
        self.website.cc_textile_order_without_payment = False

        with MockRequest(self.env, website=self.website, sale_order_id=order.id) as req:
            req.cart = order
            response = self.controller.cc_textile_order_now_confirm()

        self.assertEqual(response.location, "/shop/payment")
        self.assertEqual(order.state, "draft")

    def test_order_now_blocks_unavailable_stock(self):
        product = self._create_order_now_product("Unavailable Product", qty=1.0)
        order = self._create_order(product, qty=2.0)

        with MockRequest(self.env, website=self.website, sale_order_id=order.id) as req, self.assertRaises(ValidationError):
            req.cart = order
            self.controller.cc_textile_order_now_confirm()

        self.assertEqual(order.state, "draft")
