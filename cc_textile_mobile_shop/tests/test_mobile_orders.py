
from odoo.tests import tagged

from .common import SURAT, MobileShopCase, picture


@tagged("post_install", "-at_install")
class TestMobileShopOrders(MobileShopCase):
    """Bag, checkout through Order Now, order history, and a brand-new
    customer signing up and sending their business details."""

    def _kurti_variant(self, colour, size):
        return self.kurti.product_variant_ids.filtered(
            lambda p: {colour, size} <= set(p.product_template_attribute_value_ids.product_attribute_value_id)
        )

    def _fill_bag(self, token):
        variant = self._kurti_variant(self.rust, self.size_m)
        return self._call("cart/add", {"product_tmpl_id": self.kurti.id, "product_id": variant.id, "quantity": 2}, token)

    def _pan_image(self):
        return "data:image/png;base64," + picture(size=(40, 30)).decode()

    # ── bag ───────────────────────────────────────────────────────────────────
    def test_bag_add_update_remove(self):
        token = self._login()
        added = self._fill_bag(token)
        self.assertEqual(added["added"], 2)
        cart = added["cart"]
        self.assertEqual(cart["quantity"], 2)
        line = cart["lines"][0]
        self.assertEqual(line["product_id"], self._kurti_variant(self.rust, self.size_m).id)
        self.assertAlmostEqual(line["price_unit"], 850)
        self.assertEqual(self._call("session/status", token=token)["counts"]["cart"], 2)

        cart = self._call("cart/update", {"line_id": line["id"], "quantity": 5}, token)["cart"]
        self.assertEqual(cart["quantity"], 5)
        cart = self._call("cart/update", {"line_id": line["id"], "quantity": 0}, token)["cart"]
        self.assertEqual(cart["quantity"], 0)
        self.assertEqual(self._refused("cart/update", {"line_id": line["id"], "quantity": 1}, token), "not_found")

    def test_bundle_added_as_kit_without_catalogue_prices(self):
        token = self._login()
        cart = self._call("cart/add", {"product_tmpl_id": self.bundle.id, "quantity": 1}, token)["cart"]
        line = next(line for line in cart["lines"] if line["product_tmpl_id"] == self.bundle.id)
        self.assertAlmostEqual(line["price_unit"], 2550)
        self.assertNotIn(" @ ", line["description"])

    def test_variant_of_other_product_refused(self):
        token = self._login()
        code = self._refused("cart/add", {
            "product_tmpl_id": self.dupatta.id, "product_id": self.kurti.product_variant_ids[0].id,
        }, token)
        self.assertEqual(code, "choose_option")

    def test_minimum_order_shortfall(self):
        token = self._login()
        cart = self._call("cart/add", {"product_tmpl_id": self.dupatta.id, "quantity": 1}, token)["cart"]
        self.assertEqual(cart["min_order_shortfall"], 1500)
        self.assertFalse(cart["ready"])
        cart = self._fill_bag(token)["cart"]
        self.assertEqual(cart["min_order_shortfall"], 0)

    # ── checkout ──────────────────────────────────────────────────────────────
    def test_checkout_summary_picks_delivery(self):
        token = self._login()
        self.assertEqual(self._refused("checkout", {}, token), "empty")
        self._fill_bag(token)
        data = self._call("checkout", token=token)
        self.assertTrue(data["needs_pan"])
        self.assertFalse(data["address_incomplete"])
        self.assertTrue(data["order_now"])
        selected = [method for method in data["delivery_methods"] if method["selected"]]
        self.assertEqual(len(selected), 1)
        data = self._call("checkout", {"delivery_method_id": self.carrier.id}, token)
        selected = [method["id"] for method in data["delivery_methods"] if method["selected"]]
        self.assertEqual(selected, [self.carrier.id])

    def test_checkout_with_gst_needs_no_pan(self):
        self.gj_customer.vat = "24AAACC1206D1ZM"
        token = self._login()
        self._fill_bag(token)
        data = self._call("checkout", token=token)
        self.assertFalse(data["needs_pan"])
        self.assertEqual(data["tax_identity"]["type"], "gst")

    def test_place_order_through_order_now(self):
        token = self._login()
        self._fill_bag(token)
        self.assertEqual(self._refused("checkout/confirm", {"transport_partner_name": "VRL"}, token), "pan")
        self.assertEqual(self._refused("checkout/confirm", {"transport_partner_name": "VRL", "pan_number": "BAD"}, token), "pan")
        self.assertEqual(self._refused("checkout/confirm", {"pan_number": "ABCPE1234F", "pan_image": "!!notbase64"}, token), "invalid")
        placed = self._call("checkout/confirm", {
            "transport_partner_name": "VRL Logistics", "pan_number": "abcpe1234f",
            "pan_image": self._pan_image(), "delivery_method_id": self.carrier.id,
        }, token)
        order = self.env["sale.order"].browse(placed["order_id"])
        self.assertEqual(order.partner_id.commercial_partner_id, self.gj_customer.commercial_partner_id)
        self.assertEqual(order.cc_textile_order_now_approval_state, "pending")
        self.assertEqual(order.cc_textile_transport_partner_name, "VRL Logistics")
        self.assertEqual(order.carrier_id, self.carrier)
        self.assertEqual(self.gj_customer.commercial_partner_id._cc_textile_get_tax_identity()["type"], "pan")
        self.assertEqual(self._call("cart", token=token)["quantity"], 0)

        orders = self._call("orders", token=token)
        self.assertEqual(orders["total"], 1)
        self.assertEqual(orders["items"][0]["status"]["code"], "pending")
        self.assertEqual(orders["items"][0]["quantity"], 2)
        self.assertEqual(self._call("orders", {"status": "pending"}, token)["total"], 1)
        self.assertEqual(self._call("orders", {"status": "confirmed"}, token)["total"], 0)

        detail = self._call("order", {"order_id": order.id}, token)
        self.assertEqual(detail["name"], order.name)
        self.assertEqual(detail["transport_partner_name"], "VRL Logistics")
        self.assertEqual(len(detail["lines"]), 1)

    def test_orders_are_private(self):
        other = self.env["sale.order"].create({"partner_id": self.mh_customer.id})
        other.action_confirm()
        token = self._login()
        self.assertEqual(self._refused("order", {"order_id": other.id}, token), "not_found")
        self.assertNotIn(other.id, self._ids(self._call("orders", token=token)["items"]))

    def test_order_status_labels(self):
        order = self.env["sale.order"].create({
            "partner_id": self.gj_customer.id,
            "order_line": [(0, 0, {"product_id": self.dupatta.product_variant_id.id, "product_uom_qty": 1})],
        })
        order.action_confirm()
        token = self._login()
        item = self._call("orders", {"status": "confirmed"}, token)["items"][0]
        self.assertEqual((item["id"], item["status"]["code"]), (order.id, "confirmed"))
        order._action_cancel()
        item = self._call("orders", token=token)["items"][0]
        self.assertEqual(item["status"]["code"], "cancelled")

    def test_payment_shop_refuses_app_orders(self):
        self.website.cc_textile_order_without_payment = False
        token = self._login()
        self._fill_bag(token)
        code = self._refused("checkout/confirm", {"pan_number": "ABCPE1234F", "pan_image": self._pan_image()}, token)
        self.assertEqual(code, "payment_required")

    # ── new customer ──────────────────────────────────────────────────────────
    def test_signup_and_business_details(self):
        token = self._login("9123400077", geo=SURAT, purpose="signup", name="Kiran Desai")
        status = self._call("session/status", token=token)
        self.assertFalse(status["access"]["has_access"])
        self.assertFalse(status["geo"]["required"])  # no state yet
        self.assertEqual(self._refused("products", {}, token), "no_access")
        self.assertEqual(self._refused("cart/add", {"product_tmpl_id": self.dupatta.id}, token), "no_access")

        details = self._call("account/details", token=token)
        self.assertFalse(details["locked"])
        self.assertEqual(details["values"]["name"], "Kiran Desai")
        self.assertIn("Gujarat", [state["name"] for state in details["options"]["states"]])

        self.assertEqual(self._refused("account/details/submit", {"values": {"name": "Kiran Desai"}}, token), "invalid")
        submitted = self._call("account/details/submit", {"values": {
            "name": "Kiran Desai", "company_name": "Desai Textiles", "phone": "+919123400077",
            "city": "Ahmedabad", "state_id": self.gujarat.id, "business_type": "retailer",
            "interested_product": "all",
        }}, token)
        self.assertEqual(submitted["state"], "pending")
        partner = self._session(token).partner_id
        self.assertTrue(partner.cc_textile_details_submitted)
        self.assertTrue(self._call("account/details", token=token)["locked"])
        # now registered in Gujarat, so the fence applies -- the signup fix was in Surat
        status = self._call("session/status", token=token)
        self.assertTrue(status["geo"]["required"])
        self.assertEqual(status["approval"]["state"], "pending")
        self.assertEqual(self._refused("products", {}, token), "no_access")

    def test_signup_number_already_registered(self):
        res = self._send("9000012345", SURAT, purpose="signup", name="Someone")
        self.assertFalse(res["ok"])
        self.assertIn("already exists", res["error"])
