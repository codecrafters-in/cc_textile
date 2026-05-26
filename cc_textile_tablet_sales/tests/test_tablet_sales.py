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

    def test_add_product_caps_to_free_quantity(self):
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
        self.assertEqual(line.product_uom_qty, 4.0)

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
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.partner_id, self.partner)
        self.assertEqual(order.pricelist_id, self.pricelist)
