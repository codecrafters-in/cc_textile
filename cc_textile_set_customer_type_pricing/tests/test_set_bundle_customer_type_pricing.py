from odoo.fields import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_set_customer_type_pricing")
class TestSetBundleCustomerTypePricing(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ProductTemplate = cls.env["product.template"]
        cls.Pricelist = cls.env["product.pricelist"]
        cls.PricelistItem = cls.env["product.pricelist.item"]

        cls.retailer_type = cls.env.ref("cc_textile_customer_approval.customer_type_retailer")
        cls.wholesaler_type = cls.env.ref("cc_textile_customer_approval.customer_type_wholesaler")

        cls.retailer_pricelist = cls.Pricelist.create({"name": "Set Retailer Price Matrix"})
        cls.wholesaler_pricelist = cls.Pricelist.create({"name": "Set Wholesaler Price Matrix"})
        cls.retailer_type.pricelist_id = cls.retailer_pricelist
        cls.wholesaler_type.pricelist_id = cls.wholesaler_pricelist

        cls.set_option_product = cls.ProductTemplate.create({
            "name": "Customer Type Test Set Option Product",
            "sale_ok": True,
            "type": "consu",
            "list_price": 0.0,
        }).product_variant_id
        cls.combo = cls.env["product.combo"].create({
            "name": "Customer Type Test Set Combo",
            "combo_item_ids": [
                Command.create({
                    "product_id": cls.set_option_product.id,
                    "extra_price": 15.0,
                }),
            ],
        })
        cls.set_product = cls.ProductTemplate.create({
            "name": "Customer Type Test Set Product",
            "sale_ok": True,
            "type": "combo",
            "list_price": 120.0,
            "combo_ids": [Command.link(cls.combo.id)],
        })
        cls.textile_set = cls.env["cc.textile.set"].create({
            "name": "Customer Type Test Set",
            "code": "CT-SET",
            "product_tmpl_id": cls.set_product.id,
            "combo_id": cls.combo.id,
        })
        cls.set_product.cc_textile_set_id = cls.textile_set
        cls.set_option = cls.env["cc.textile.set.option"].create({
            "name": "Customer Type Test Set Option",
            "set_id": cls.textile_set.id,
            "product_tmpl_id": cls.set_option_product.product_tmpl_id.id,
            "product_id": cls.set_option_product.id,
        })
        cls.set_option_product.product_tmpl_id.cc_textile_set_option_id = cls.set_option

        cls.bundle_product_template = cls.ProductTemplate.create({
            "name": "Customer Type Test Bundle Product",
            "sale_ok": True,
            "type": "consu",
            "is_storable": True,
            "list_price": 150.0,
        })
        cls.bundle_product = cls.bundle_product_template.product_variant_id
        cls.bundle = cls.env["cc.textile.bundle"].create({
            "name": "Customer Type Test Bundle",
            "code": "CT-BUNDLE",
            "product_tmpl_id": cls.bundle_product_template.id,
            "product_id": cls.bundle_product.id,
        })

    def _open_wizard(self, record):
        action = record.action_open_cc_textile_customer_type_prices()
        return self.env[action["res_model"]].with_context(action["context"]).create({})

    def _wizard_line(self, wizard, customer_type):
        return wizard.line_ids.filtered(lambda line: line.customer_type_id == customer_type)

    def _open_option_matrix_wizard(self):
        action = self.textile_set.action_open_cc_textile_option_customer_type_prices()
        return self.env[action["res_model"]].with_context(action["context"]).create({})

    def _option_matrix_cell(self, wizard, option, customer_type):
        row = next(
            row
            for row in wizard.matrix_data["rows"]
            if row["option_id"] == option.id
        )
        return row["cells"][str(customer_type.id)]

    def _update_option_matrix_cell(self, wizard, option, customer_type, price_input):
        matrix = wizard.matrix_data
        row = next(
            row
            for row in matrix["rows"]
            if row["option_id"] == option.id
        )
        row["cells"][str(customer_type.id)]["price_input"] = price_input
        wizard.matrix_data = matrix

    def test_set_uses_generated_combo_product_template_for_customer_type_prices(self):
        summary = self.textile_set.cc_textile_customer_type_price_summary

        self.assertIn("Retailer", summary)
        self.assertIn("120.00", summary)
        self.assertIn("Base Price", summary)

        action = self.textile_set.action_open_cc_textile_customer_type_prices()
        self.assertEqual(action["context"]["default_product_tmpl_id"], self.set_product.id)
        self.assertNotIn("default_product_id", action["context"])

        wizard = self._open_wizard(self.textile_set)
        self._wizard_line(wizard, self.retailer_type).price_input = "101"
        wizard.action_apply()

        rule = self.PricelistItem.search([
            ("cc_textile_customer_type_price_managed", "=", True),
            ("cc_textile_customer_type_id", "=", self.retailer_type.id),
            ("pricelist_id", "=", self.retailer_pricelist.id),
            ("product_tmpl_id", "=", self.set_product.id),
            ("product_id", "=", False),
            ("applied_on", "=", "1_product"),
        ])
        self.assertEqual(rule.fixed_price, 101.0)

    def test_set_summary_reflects_manual_pricelist_changes(self):
        manual_rule = self.PricelistItem.create({
            "pricelist_id": self.retailer_pricelist.id,
            "product_tmpl_id": self.set_product.id,
            "applied_on": "1_product",
            "compute_price": "fixed",
            "fixed_price": 111.0,
        })

        self.textile_set.invalidate_recordset(["cc_textile_customer_type_price_summary"])
        self.assertIn("111.00", self.textile_set.cc_textile_customer_type_price_summary)
        self.assertEqual(self._wizard_line(self._open_wizard(self.textile_set), self.retailer_type).price_input, "111.00")

        manual_rule.fixed_price = 112.0
        self.textile_set.invalidate_recordset(["cc_textile_customer_type_price_summary"])
        self.assertIn("112.00", self.textile_set.cc_textile_customer_type_price_summary)
        self.assertEqual(self._wizard_line(self._open_wizard(self.textile_set), self.retailer_type).price_input, "112.00")

    def test_set_option_matrix_inherits_set_customer_type_price_plus_extra(self):
        self.set_product._cc_textile_apply_customer_type_price(self.retailer_type, 101.0)

        wizard = self._open_option_matrix_wizard()
        cell = self._option_matrix_cell(wizard, self.set_option, self.retailer_type)

        self.assertEqual(cell["price_input"], "116.00")
        self.assertEqual(cell["status_key"], "inherited_set_price")
        self.assertIn("116.00", self.textile_set.cc_textile_option_customer_type_price_summary)

    def test_set_option_matrix_writes_option_product_pricelist_rule(self):
        self.set_product._cc_textile_apply_customer_type_price(self.retailer_type, 101.0)
        wizard = self._open_option_matrix_wizard()
        self._update_option_matrix_cell(wizard, self.set_option, self.retailer_type, "135")

        wizard.action_apply()

        rule = self.PricelistItem.search([
            ("cc_textile_customer_type_price_managed", "=", True),
            ("cc_textile_customer_type_id", "=", self.retailer_type.id),
            ("pricelist_id", "=", self.retailer_pricelist.id),
            ("product_tmpl_id", "=", self.set_option_product.product_tmpl_id.id),
            ("product_id", "=", False),
            ("applied_on", "=", "1_product"),
        ])
        self.assertEqual(rule.fixed_price, 135.0)
        self.assertEqual(self.retailer_pricelist._get_product_price(self.set_option_product, 1.0), 135.0)

    def test_set_option_matrix_reflects_manual_pricelist_changes(self):
        manual_rule = self.PricelistItem.create({
            "pricelist_id": self.wholesaler_pricelist.id,
            "product_tmpl_id": self.set_option_product.product_tmpl_id.id,
            "applied_on": "1_product",
            "compute_price": "fixed",
            "fixed_price": 141.0,
        })

        self.assertEqual(
            self._option_matrix_cell(self._open_option_matrix_wizard(), self.set_option, self.wholesaler_type)["price_input"],
            "141.00",
        )

        manual_rule.fixed_price = 142.0
        self.assertEqual(
            self._option_matrix_cell(self._open_option_matrix_wizard(), self.set_option, self.wholesaler_type)["price_input"],
            "142.00",
        )

    def test_set_option_matrix_clear_removes_managed_override(self):
        self.set_product._cc_textile_apply_customer_type_price(self.retailer_type, 101.0)
        self.set_option_product.product_tmpl_id._cc_textile_apply_customer_type_price(self.retailer_type, 135.0)
        wizard = self._open_option_matrix_wizard()
        self._update_option_matrix_cell(wizard, self.set_option, self.retailer_type, "")

        wizard.action_apply()

        rule = self.PricelistItem.search([
            ("cc_textile_customer_type_price_managed", "=", True),
            ("cc_textile_customer_type_id", "=", self.retailer_type.id),
            ("pricelist_id", "=", self.retailer_pricelist.id),
            ("product_tmpl_id", "=", self.set_option_product.product_tmpl_id.id),
            ("applied_on", "=", "1_product"),
        ])
        self.assertFalse(rule)
        self.assertEqual(
            self._option_matrix_cell(self._open_option_matrix_wizard(), self.set_option, self.retailer_type)["price_input"],
            "116.00",
        )

    def test_textile_set_combo_item_order_line_uses_option_price_override(self):
        partner = self.env["res.partner"].create({"name": "Set Price Partner"})
        order = self.env["sale.order"].create({
            "partner_id": partner.id,
            "pricelist_id": self.retailer_pricelist.id,
        })
        self.set_product._cc_textile_apply_customer_type_price(self.retailer_type, 101.0)
        parent_line = self.env["sale.order.line"].create({
            "order_id": order.id,
            "product_id": self.set_product.product_variant_id.id,
            "product_uom_qty": 1.0,
        })
        child_line = self.env["sale.order.line"].create({
            "order_id": order.id,
            "product_id": self.set_option_product.id,
            "product_uom_qty": 1.0,
            "linked_line_id": parent_line.id,
            "combo_item_id": self.combo.combo_item_ids.id,
        })
        self.assertEqual(child_line.price_unit, 116.0)

        self.set_option_product.product_tmpl_id._cc_textile_apply_customer_type_price(self.retailer_type, 135.0)
        child_line._compute_pricelist_item_id()
        child_line.with_context(force_price_recomputation=True)._compute_price_unit()
        self.assertEqual(child_line.price_unit, 135.0)

    def test_bundle_uses_generated_variant_for_customer_type_prices(self):
        self.bundle_product_template._cc_textile_apply_customer_type_price(self.retailer_type, 130.0)

        summary = self.bundle.cc_textile_customer_type_price_summary
        self.assertIn("Retailer", summary)
        self.assertIn("130.00", summary)
        self.assertIn("Product Price", summary)

        action = self.bundle.action_open_cc_textile_customer_type_prices()
        self.assertEqual(action["context"]["default_product_id"], self.bundle_product.id)
        self.assertEqual(action["context"]["default_product_tmpl_id"], self.bundle_product_template.id)

        wizard = self._open_wizard(self.bundle)
        retailer_line = self._wizard_line(wizard, self.retailer_type)
        self.assertEqual(retailer_line.price_input, "130.00")
        self.assertIn("Product Price", retailer_line.status)

        retailer_line.price_input = "125"
        wizard.action_apply()

        variant_rule = self.PricelistItem.search([
            ("cc_textile_customer_type_price_managed", "=", True),
            ("cc_textile_customer_type_id", "=", self.retailer_type.id),
            ("pricelist_id", "=", self.retailer_pricelist.id),
            ("product_tmpl_id", "=", self.bundle_product_template.id),
            ("product_id", "=", self.bundle_product.id),
            ("applied_on", "=", "0_product_variant"),
        ])
        self.assertEqual(variant_rule.fixed_price, 125.0)
        self.assertEqual(self.retailer_pricelist._get_product_price(self.bundle_product, 1.0), 125.0)

    def test_bundle_summary_reflects_manual_variant_pricelist_changes(self):
        manual_rule = self.PricelistItem.create({
            "pricelist_id": self.wholesaler_pricelist.id,
            "product_tmpl_id": self.bundle_product_template.id,
            "product_id": self.bundle_product.id,
            "applied_on": "0_product_variant",
            "compute_price": "fixed",
            "fixed_price": 118.0,
        })

        self.bundle.invalidate_recordset(["cc_textile_customer_type_price_summary"])
        self.assertIn("118.00", self.bundle.cc_textile_customer_type_price_summary)
        self.assertEqual(self._wizard_line(self._open_wizard(self.bundle), self.wholesaler_type).price_input, "118.00")

        manual_rule.fixed_price = 119.0
        self.bundle.invalidate_recordset(["cc_textile_customer_type_price_summary"])
        self.assertIn("119.00", self.bundle.cc_textile_customer_type_price_summary)
        self.assertEqual(self._wizard_line(self._open_wizard(self.bundle), self.wholesaler_type).price_input, "119.00")

    # ------------------------------------------------------------------
    # Bundle composer customer-type pricing
    # ------------------------------------------------------------------
    def _managed_price(self, pricelist, customer_type, template, variant=False):
        domain = [
            ("cc_textile_customer_type_price_managed", "=", True),
            ("cc_textile_customer_type_id", "=", customer_type.id),
            ("pricelist_id", "=", pricelist.id),
            ("product_tmpl_id", "=", template.id),
        ]
        if variant:
            domain += [("product_id", "=", variant.id), ("applied_on", "=", "0_product_variant")]
        else:
            domain += [("product_id", "=", False), ("applied_on", "=", "1_product")]
        rule = self.PricelistItem.search(domain)
        return rule.fixed_price if rule else None

    def test_composer_create_writes_customer_type_prices_at_every_level(self):
        payload = {
            "bundle_name": "Composer CT Bundle",
            "bundle_price": 1000.0,
            "bundle_ct_prices": {
                str(self.retailer_type.id): 1100.0,
                str(self.wholesaler_type.id): 900.0,
            },
            "sets": [{
                "mode": "new",
                "set_name": "Composer CT Set A",
                "set_price": 500.0,
                "set_ct_prices": {
                    str(self.retailer_type.id): 520.0,
                    str(self.wholesaler_type.id): 460.0,
                },
                "quantity": 2,
                "components": [
                    {
                        "garment_name": "Composer CT Kurti",
                        "size_name": "CT M",
                        "price": 300.0,
                        "ct_prices": {
                            str(self.retailer_type.id): 310.0,
                            str(self.wholesaler_type.id): 280.0,
                        },
                        "quantity": 1,
                    },
                    {
                        "garment_name": "Composer CT Bottom",
                        "size_name": "CT M",
                        "price": 200.0,
                        "ct_prices": {
                            str(self.retailer_type.id): 210.0,
                            str(self.wholesaler_type.id): 180.0,
                        },
                        "quantity": 1,
                    },
                ],
            }],
        }

        action = self.env["cc.textile.bundle.composer"].composer_create(payload)

        bundle_tmpl = self.ProductTemplate.browse(action["res_id"])
        bundle = bundle_tmpl.cc_textile_bundle_id
        self.assertEqual(bundle.kind, "bundle")
        # Base prices flow straight into list_price (unchanged behaviour).
        self.assertEqual(bundle_tmpl.list_price, 1000.0)

        set_bundle = self.env["cc.textile.bundle"].search([
            ("name", "=", "Composer CT Set A"), ("kind", "=", "set"),
        ])
        self.assertEqual(len(set_bundle), 1)
        self.assertEqual(set_bundle.product_tmpl_id.list_price, 500.0)

        kurti = self.env["product.product"].search([("name", "=", "Composer CT Kurti")])
        bottom = self.env["product.product"].search([("name", "=", "Composer CT Bottom")])
        self.assertEqual(len(kurti), 1)
        self.assertEqual(len(bottom), 1)

        # Bundle-level customer-type rules (product template).
        self.assertEqual(
            self._managed_price(self.retailer_pricelist, self.retailer_type, bundle_tmpl), 1100.0
        )
        self.assertEqual(
            self._managed_price(self.wholesaler_pricelist, self.wholesaler_type, bundle_tmpl), 900.0
        )
        # Set-level rules (set product template).
        self.assertEqual(
            self._managed_price(self.retailer_pricelist, self.retailer_type, set_bundle.product_tmpl_id),
            520.0,
        )
        self.assertEqual(
            self._managed_price(self.wholesaler_pricelist, self.wholesaler_type, set_bundle.product_tmpl_id),
            460.0,
        )
        # Piece-level rules (garment variants).
        self.assertEqual(
            self._managed_price(self.retailer_pricelist, self.retailer_type, kurti.product_tmpl_id, kurti),
            310.0,
        )
        self.assertEqual(
            self._managed_price(self.wholesaler_pricelist, self.wholesaler_type, bottom.product_tmpl_id, bottom),
            180.0,
        )

        # Pricelist resolution returns the customer-type bundle price.
        self.assertEqual(self.retailer_pricelist._get_product_price(bundle.product_id, 1.0), 1100.0)
        self.assertEqual(self.wholesaler_pricelist._get_product_price(bundle.product_id, 1.0), 900.0)

    def test_composer_create_skips_customer_types_without_pricelist(self):
        # A customer type with no pricelist must be silently ignored (no crash).
        vip_type = self.env.ref("cc_textile_customer_approval.customer_type_vip")
        vip_type.pricelist_id = False

        payload = {
            "bundle_name": "Composer CT Bundle No Pricelist",
            "bundle_price": 800.0,
            "bundle_ct_prices": {
                str(self.retailer_type.id): 850.0,
                str(vip_type.id): 700.0,
            },
            "sets": [{
                "mode": "new",
                "set_name": "Composer CT Set B",
                "set_price": 400.0,
                "set_ct_prices": {str(self.retailer_type.id): 420.0},
                "quantity": 1,
                "components": [{
                    "garment_name": "Composer CT Dupatta",
                    "size_name": "CT M",
                    "price": 400.0,
                    "ct_prices": {str(self.retailer_type.id): 420.0},
                    "quantity": 1,
                }],
            }],
        }

        action = self.env["cc.textile.bundle.composer"].composer_create(payload)
        bundle_tmpl = self.ProductTemplate.browse(action["res_id"])

        self.assertEqual(
            self._managed_price(self.retailer_pricelist, self.retailer_type, bundle_tmpl), 850.0
        )
        # No rule written for the pricelist-less VIP type.
        vip_rules = self.PricelistItem.search([
            ("cc_textile_customer_type_id", "=", vip_type.id),
            ("product_tmpl_id", "=", bundle_tmpl.id),
        ])
        self.assertFalse(vip_rules)
