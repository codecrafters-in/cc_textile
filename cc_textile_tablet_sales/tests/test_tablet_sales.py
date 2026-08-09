from odoo.fields import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_tablet_sales")
class TestTextileTabletSales(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].get_current_website()
        cls.warehouse = cls.website.warehouse_id or cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.env.company.id)],
            limit=1,
        )
        cls.currency = cls.env.company.currency_id
        cls.pricelist = cls.env["product.pricelist"].create({
            "name": "Tablet Wholesale",
            "currency_id": cls.currency.id,
        })
        cls.customer_type = cls.env["cc.textile.customer.type"].create({
            "name": "Tablet Wholesale",
            "code": "TABLET-WHOLESALE",
            "pricelist_id": cls.pricelist.id,
        })
        cls.partner = cls.env["res.partner"].create({
            "name": "Tablet Customer",
            "customer_rank": 1,
            "cc_textile_customer_type_id": cls.customer_type.id,
            "cc_textile_details_submitted": True,
            "cc_textile_approval_state": "approved",
            "property_product_pricelist": cls.pricelist.id,
        })

    def _create_product(self, name, price=100.0, barcode=False, qty=20.0):
        template = self.env["product.template"].create({
            "name": name,
            "sale_ok": True,
            "is_storable": True,
            "allow_out_of_stock_order": False,
            "list_price": price,
            "barcode": barcode,
            "cc_textile_visible_customer_type_ids": [Command.set(self.customer_type.ids)],
        })
        product = template.product_variant_id
        if qty and self.warehouse:
            self.env["stock.quant"]._update_available_quantity(
                product,
                self.warehouse.lot_stock_id,
                qty,
            )
        return product

    def _create_tablet_order(self):
        return self.env["sale.order"].cc_textile_tablet_create_order(self.partner.id)

    def test_product_search_uses_customer_type_pricelist(self):
        product = self._create_product("Tablet Shirt", price=100.0, barcode="TAB-SHIRT")
        self.env["product.pricelist.item"].create({
            "pricelist_id": self.pricelist.id,
            "applied_on": "0_product_variant",
            "product_tmpl_id": product.product_tmpl_id.id,
            "product_id": product.id,
            "compute_price": "fixed",
            "fixed_price": 80.0,
        })

        products = self.env["sale.order"].cc_textile_tablet_search_products_for_partner(
            self.partner.id,
            [],
            "Tablet Shirt",
            False,
            10,
        )

        product_row = next(row for row in products if row["id"] == product.id)
        self.assertEqual(product_row["price"], 80.0)

    def test_draft_preview_recomputes_quantity_pricelist_rule_until_manual_override(self):
        product = self._create_product("Tablet Tier Price", price=100.0, barcode="TAB-TIER")
        self.env["product.pricelist.item"].create({
            "pricelist_id": self.pricelist.id,
            "applied_on": "0_product_variant",
            "product_tmpl_id": product.product_tmpl_id.id,
            "product_id": product.id,
            "min_quantity": 5.0,
            "compute_price": "fixed",
            "fixed_price": 70.0,
        })

        products = self.env["sale.order"].cc_textile_tablet_search_products_for_partner(
            self.partner.id,
            [],
            "Tablet Tier Price",
            False,
            10,
        )
        product_row = next(row for row in products if row["id"] == product.id)
        preview = self.env["sale.order"].cc_textile_tablet_preview_order(
            self.partner.id,
            [{
                "local_id": "draft-1",
                "product_id": product.id,
                "quantity": 5.0,
                "price_unit": product_row["price"],
                "price_manually_set": False,
                "discount": 0.0,
            }],
            False,
            0.0,
        )

        self.assertAlmostEqual(preview["lines"][0]["price_unit"], 70.0)

        preview = self.env["sale.order"].cc_textile_tablet_preview_order(
            self.partner.id,
            [{
                "local_id": "draft-1",
                "product_id": product.id,
                "quantity": 8.0,
                "price_unit": 64.0,
                "price_manually_set": True,
                "discount": 0.0,
            }],
            False,
            0.0,
        )

        self.assertAlmostEqual(preview["lines"][0]["price_unit"], 64.0)

    def test_add_product_allows_over_ordering(self):
        product = self._create_product("Tablet Limited Stock", price=50.0, qty=4.0)
        order_payload = self._create_tablet_order()

        order_payload = self.env["sale.order"].cc_textile_tablet_add_product(
            order_payload["id"],
            product.id,
            10,
        )

        line = self.env["sale.order"].browse(order_payload["id"]).order_line.filtered(
            lambda order_line: order_line.product_id == product
        )
        self.assertEqual(line.product_uom_qty, 10.0)

    def test_update_line_allows_over_ordering_and_shows_negative_free(self):
        product = self._create_product("Tablet Over Update", price=50.0, qty=5.0)
        order_payload = self._create_tablet_order()
        order_payload = self.env["sale.order"].cc_textile_tablet_add_product(
            order_payload["id"],
            product.id,
            2,
        )
        line_payload = next(
            line for line in order_payload["lines"] if line["product_id"] == product.id
        )

        order_payload = self.env["sale.order"].cc_textile_tablet_update_line(
            line_payload["id"],
            quantity=50,
        )

        line = self.env["sale.order"].browse(order_payload["id"]).order_line.filtered(
            lambda order_line: order_line.product_id == product
        )
        self.assertEqual(line.product_uom_qty, 50.0)
        line_payload = next(
            payload_line for payload_line in order_payload["lines"]
            if payload_line["product_id"] == product.id
        )
        self.assertEqual(line_payload["free_qty"], 5.0)
        self.assertEqual(line_payload["available_qty"], -45.0)
        self.assertFalse(line_payload["is_available"])

    def test_preview_payload_negative_free_qty(self):
        product = self._create_product("Tablet Negative Free", price=50.0, qty=5.0)

        preview = self.env["sale.order"].cc_textile_tablet_preview_order(
            self.partner.id,
            [{
                "local_id": "draft-1",
                "product_id": product.id,
                "quantity": 8.0,
                "price_unit": 50.0,
                "price_manually_set": False,
                "discount": 0.0,
            }],
            False,
            0.0,
        )

        self.assertEqual(preview["lines"][0]["free_qty"], 5.0)
        self.assertEqual(preview["lines"][0]["available_qty"], -3.0)
        self.assertFalse(preview["lines"][0]["is_available"])

    def test_website_cart_add_still_caps(self):
        # The over-ordering bypass must stay tablet-only: a plain _cart_add
        # (website checkout path) still caps to the free quantity.
        product = self._create_product("Website Capped Stock", price=50.0, qty=4.0)
        order_payload = self._create_tablet_order()
        order = self.env["sale.order"].browse(order_payload["id"])

        order._cart_add(product_id=product.id, quantity=10, uom_id=product.uom_id.id)

        line = order.order_line.filtered(lambda order_line: order_line.product_id == product)
        self.assertEqual(line.product_uom_qty, 4.0)

    def test_tablet_logistics_saved_and_remembered(self):
        product = self._create_product("Tablet Logistics Product", price=100.0, qty=10.0)
        transport = self.env["res.partner"].create({
            "name": "Logistic 1",
            "is_transport": True,
        })
        agent_partner = self.env["res.partner"].create({"name": "Agent 1"})
        agent = self.env["cc.textile.agent"].create({"partner_id": agent_partner.id})
        draft_lines = [{
            "local_id": "draft-1",
            "product_id": product.id,
            "quantity": 2.0,
            "price_unit": 100.0,
            "discount": 0.0,
        }]

        confirmed = self.env["sale.order"].cc_textile_tablet_confirm_order_from_tablet(
            self.partner.id,
            draft_lines,
            {"transport_id": transport.id, "agent_id": agent.id},
            False,
        )

        order = self.env["sale.order"].browse(confirmed["id"])
        self.assertEqual(order.cc_textile_transport_id, transport)
        self.assertEqual(order.cc_textile_agent_id, agent)
        commercial = self.partner.commercial_partner_id
        self.assertEqual(commercial.cc_textile_last_transport_id, transport)
        self.assertEqual(commercial.cc_textile_agent_id, agent)
        self.assertEqual(confirmed["transport_id"], transport.id)
        self.assertEqual(confirmed["agent_id"], agent.id)

        # The next order for the same customer prefills both.
        draft = self.env["sale.order"].cc_textile_tablet_start_order(self.partner.id)
        defaults = draft["logistics_defaults"]
        self.assertEqual(defaults["transport_id"], transport.id)
        self.assertEqual(defaults["transport_name"], "Logistic 1")
        self.assertEqual(defaults["agent_id"], agent.id)
        self.assertEqual(defaults["agent_name"], "Agent 1")

    def test_tablet_orders_use_tablet_source(self):
        product = self._create_product("Tablet Source Product", price=100.0, qty=10.0)
        draft_lines = [{
            "local_id": "draft-1",
            "product_id": product.id,
            "quantity": 2.0,
            "price_unit": 100.0,
            "discount": 0.0,
        }]

        confirmed = self.env["sale.order"].cc_textile_tablet_confirm_order_from_tablet(
            self.partner.id,
            draft_lines,
            False,
            False,
        )

        order = self.env["sale.order"].browse(confirmed["id"])
        self.assertEqual(order.cc_textile_order_now_source, "tablet")
        tablet_domain = [
            ("cc_textile_order_now_requires_approval", "=", True),
            ("cc_textile_order_now_approval_state", "=", "pending"),
            ("cc_textile_order_now_source", "=", "tablet"),
        ]
        website_domain = [
            ("cc_textile_order_now_requires_approval", "=", True),
            ("cc_textile_order_now_approval_state", "=", "pending"),
            ("cc_textile_order_now_source", "!=", "tablet"),
        ]
        self.assertIn(order, self.env["sale.order"].search(tablet_domain))
        self.assertNotIn(order, self.env["sale.order"].search(website_domain))

    def test_add_textile_set_creates_combo_parent_and_option_line(self):
        option_product = self._create_product("Tablet Set Option Red M", price=0.0, qty=7.0)
        combo = self.env["product.combo"].create({
            "name": "Tablet Set Options",
            "combo_item_ids": [Command.create({"product_id": option_product.id, "extra_price": 15.0})],
        })
        textile_set = self.env["cc.textile.set"].create({
            "name": "Tablet Design Set",
            "code": "TAB-SET",
        })
        combo_template = self.env["product.template"].create({
            "name": "Tablet Design Set",
            "type": "combo",
            "sale_ok": True,
            "list_price": 200.0,
            "combo_ids": [Command.link(combo.id)],
            "cc_textile_set_id": textile_set.id,
            "cc_textile_visible_customer_type_ids": [Command.set(self.customer_type.ids)],
        })
        textile_set.write({
            "product_tmpl_id": combo_template.id,
            "combo_id": combo.id,
        })
        option = self.env["cc.textile.set.option"].create({
            "set_id": textile_set.id,
            "name": "Red / M",
            "product_tmpl_id": option_product.product_tmpl_id.id,
            "product_id": option_product.id,
            "combo_item_id": combo.combo_item_ids.id,
        })
        option_product.product_tmpl_id.cc_textile_set_option_id = option.id
        order_payload = self._create_tablet_order()

        self.env["sale.order"].cc_textile_tablet_add_product(
            order_payload["id"],
            combo_template.product_variant_id.id,
            2,
            combo.combo_item_ids.id,
        )

        order = self.env["sale.order"].browse(order_payload["id"])
        combo_line = order.order_line.filtered(lambda line: line.product_id == combo_template.product_variant_id)
        option_line = order.order_line.filtered(lambda line: line.combo_item_id == combo.combo_item_ids)
        self.assertEqual(combo_line.product_uom_qty, 2.0)
        self.assertEqual(option_line.linked_line_id, combo_line)
        self.assertEqual(option_line.product_uom_qty, 2.0)

    def test_tablet_draft_creates_sale_order_only_on_confirm(self):
        product = self._create_product("Tablet Confirm Later", price=120.0, qty=12.0)
        before_count = self.env["sale.order"].search_count([
            ("partner_id", "=", self.partner.id),
            ("origin", "=", "Tablet Sales"),
        ])

        draft = self.env["sale.order"].cc_textile_tablet_start_order(self.partner.id)
        self.assertFalse(draft["id"])
        self.assertEqual(
            self.env["sale.order"].search_count([
                ("partner_id", "=", self.partner.id),
                ("origin", "=", "Tablet Sales"),
            ]),
            before_count,
        )

        products = self.env["sale.order"].cc_textile_tablet_search_products_for_partner(
            self.partner.id,
            [],
            "Tablet Confirm Later",
            False,
            10,
        )
        product_row = next(row for row in products if row["id"] == product.id)
        draft_lines = [{
            "local_id": "draft-1",
            "product_id": product.id,
            "quantity": 2.0,
            "price_unit": product_row["price"],
            "discount": 0.0,
        }]
        preview = self.env["sale.order"].cc_textile_tablet_preview_order(
            self.partner.id,
            draft_lines,
            False,
            0.0,
        )
        self.assertFalse(preview["id"])
        self.assertEqual(len(preview["lines"]), 1)
        self.assertEqual(
            self.env["sale.order"].search_count([
                ("partner_id", "=", self.partner.id),
                ("origin", "=", "Tablet Sales"),
            ]),
            before_count,
        )

        confirmed = self.env["sale.order"].cc_textile_tablet_confirm_order_from_tablet(
            self.partner.id,
            draft_lines,
            False,
            0.0,
        )
        self.assertTrue(confirmed["id"])
        order = self.env["sale.order"].browse(confirmed["id"])
        # Tablet orders stay draft until a manager approves them.
        self.assertEqual(order.state, "draft")
        self.assertTrue(order.cc_textile_order_now_requires_approval)
        self.assertEqual(order.cc_textile_order_now_approval_state, "pending")
        self.assertEqual(order.partner_id, self.partner)
        self.assertEqual(order.pricelist_id, self.pricelist)

    def test_customer_create_and_update_round_trips_every_form_field(self):
        """The app's form and its record view must show the same fields.

        Everything the customer screen renders has to survive create -> read ->
        update, or the form quietly drops what the record still displays.
        """
        Sale = self.env["sale.order"]
        country = self.env.ref("base.in")
        state = self.env["res.country.state"].search(
            [("country_id", "=", country.id)], limit=1
        )
        other_state = self.env["res.country.state"].search(
            [("country_id", "=", country.id), ("id", "!=", state.id)], limit=1
        )

        created = Sale.cc_textile_tablet_create_customer({
            "name": "Field Parity Shop",
            "phone": "+91 90000 12345",
            "alt_phone": "+91 90000 54321",
            "email": "parity@example.com",
            "vat": False,
            "business_type": "retailer",
            "gst_available": False,
            "customer_type_id": self.customer_type.id,
            "street": "12 Main Bazaar",
            "street2": "Near Clock Tower",
            "city": "Surat",
            "zip": "395002",
            "country_id": country.id,
            "state_id": state.id,
            "addresses": [{
                "type": "delivery",
                "name": "Godown",
                "street": "Plot 9",
                "city": "Surat",
                "zip": "395003",
                "state_id": state.id,
                "country_id": country.id,
                "phone": "+91 90000 11111",
            }],
        })

        self.assertEqual(created["email"], "parity@example.com")
        self.assertEqual(created["business_type"], "retailer")
        self.assertEqual(created["street2"], "Near Clock Tower")
        self.assertEqual(created["state_id"], state.id)
        self.assertEqual(created["state_name"], state.name)
        self.assertEqual(created["country_id"], country.id)
        self.assertEqual(created["country"], country.name)
        self.assertEqual(len(created["addresses"]), 1)
        self.assertEqual(created["addresses"][0]["state_id"], state.id)
        self.assertEqual(created["addresses"][0]["country_id"], country.id)

        updated = Sale.cc_textile_tablet_update_customer(created["id"], {
            "email": "changed@example.com",
            "business_type": "wholesaler",
            "street2": "Opposite Bus Stand",
            "state_id": other_state.id,
            "country_id": country.id,
            "addresses": [{
                "id": created["addresses"][0]["id"],
                "type": "delivery",
                "name": "Godown",
                "state_id": other_state.id,
                "country_id": country.id,
            }],
        })

        self.assertEqual(updated["email"], "changed@example.com")
        self.assertEqual(updated["business_type"], "wholesaler")
        self.assertEqual(updated["street2"], "Opposite Bus Stand")
        self.assertEqual(updated["state_id"], other_state.id)
        self.assertEqual(updated["addresses"][0]["state_id"], other_state.id)

    def test_country_and_state_lookups(self):
        Sale = self.env["sale.order"]
        country = self.env.ref("base.in")

        countries = Sale.cc_textile_tablet_search_countries("india")
        self.assertIn(country.id, [row["id"] for row in countries])

        states = Sale.cc_textile_tablet_search_states(country.id)
        self.assertTrue(states)
        self.assertTrue(all(row["name"] for row in states))
        # States repeat across countries, so there is nothing to list without one.
        self.assertEqual(Sale.cc_textile_tablet_search_states(False), [])
