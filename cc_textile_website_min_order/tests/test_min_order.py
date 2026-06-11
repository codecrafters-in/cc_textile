from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.website_sale.tests.common import WebsiteSaleCommon
from odoo.addons.cc_textile_website_min_order.controllers.main import WebsiteSaleMinOrder


@tagged("post_install", "-at_install", "cc_textile_website_min_order")
class TestWebsiteMinOrder(WebsiteSaleCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.controller = WebsiteSaleMinOrder()
        cls.min_order_product = cls.env["product.product"].create({
            "name": "Min Order Test Product",
            "sale_ok": True,
            "website_published": True,
            "lst_price": 100.0,
        })
        cls.min_order_customer = cls.env["res.partner"].create({
            "name": "Min Order Customer",
            "email": "min-order-customer@example.com",
        })

    def _create_order(self, qty=1.0):
        return self.env["sale.order"].create({
            "partner_id": self.min_order_customer.id,
            "website_id": self.website.id,
            "order_line": [Command.create({
                "product_id": self.min_order_product.id,
                "product_uom_qty": qty,
            })],
        })

    def _min_order_errors(self, order):
        return [
            error for error in self.controller._get_shop_payment_errors(order)
            if "minimum order amount" in error[1]
        ]

    def test_order_below_minimum_is_blocked(self):
        self.website.cc_textile_min_order_amount = 10000.0
        order = self._create_order(qty=1.0)
        self.assertTrue(self._min_order_errors(order))
        self.assertFalse(order._is_cart_ready())
        with self.assertRaises(ValidationError):
            order._check_cart_is_ready_to_be_paid()

    def test_order_at_or_above_minimum_passes(self):
        self.website.cc_textile_min_order_amount = 100.0
        order = self._create_order(qty=2.0)
        self.assertFalse(self._min_order_errors(order))
        self.assertFalse(order._cc_textile_min_order_shortfall())
        self.assertTrue(order._is_cart_ready())

    def test_zero_minimum_means_no_limit(self):
        self.website.cc_textile_min_order_amount = 0.0
        order = self._create_order(qty=1.0)
        self.assertFalse(self._min_order_errors(order))
        self.assertFalse(order._cc_textile_min_order_shortfall())
