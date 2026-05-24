from odoo.fields import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_customer_type_pricing")
class TestCustomerTypePricing(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ProductTemplate = cls.env["product.template"]
        cls.Pricelist = cls.env["product.pricelist"]
        cls.PricelistItem = cls.env["product.pricelist.item"]

        cls.retailer_type = cls.env.ref("cc_textile_customer_approval.customer_type_retailer")
        cls.wholesaler_type = cls.env.ref("cc_textile_customer_approval.customer_type_wholesaler")

        cls.retailer_pricelist = cls.Pricelist.create({"name": "Retailer Price Matrix"})
        cls.wholesaler_pricelist = cls.Pricelist.create({"name": "Wholesaler Price Matrix"})
        cls.retailer_type.pricelist_id = cls.retailer_pricelist
        cls.wholesaler_type.pricelist_id = cls.wholesaler_pricelist

        cls.product = cls.ProductTemplate.create({
            "name": "Customer Type Price Product",
            "sale_ok": True,
            "type": "consu",
            "list_price": 100.0,
        })

    def _open_wizard(self):
        action = self.product.action_open_cc_textile_customer_type_prices()
        return self.env[action["res_model"]].with_context(action["context"]).create({})

    def _open_variant_wizard(self, variant):
        action = variant.action_open_cc_textile_customer_type_prices()
        return self.env[action["res_model"]].with_context(action["context"]).create({})

    def _open_variant_matrix_wizard(self, product):
        action = product.action_open_cc_textile_variant_customer_type_prices()
        return self.env[action["res_model"]].with_context(action["context"]).create({})

    def _wizard_line(self, wizard, customer_type):
        return wizard.line_ids.filtered(lambda line: line.customer_type_id == customer_type)

    def _matrix_cell(self, wizard, product, customer_type):
        product_row = next(
            row
            for row in wizard.matrix_data["rows"]
            if row["product_id"] == product.id
        )
        return product_row["cells"][str(customer_type.id)]

    def _update_matrix_cell(self, wizard, product, customer_type, price_input):
        matrix_data = wizard.matrix_data
        for row in matrix_data["rows"]:
            if row["product_id"] == product.id:
                row["cells"][str(customer_type.id)]["price_input"] = price_input
        wizard.matrix_data = matrix_data

    def _managed_rule(self, customer_type):
        return self.PricelistItem.search([
            ("cc_textile_customer_type_price_managed", "=", True),
            ("cc_textile_customer_type_id", "=", customer_type.id),
            ("product_tmpl_id", "=", self.product.id),
            ("product_id", "=", False),
        ])

    def _managed_variant_rule(self, product, customer_type):
        return self.PricelistItem.search([
            ("cc_textile_customer_type_price_managed", "=", True),
            ("cc_textile_customer_type_id", "=", customer_type.id),
            ("product_tmpl_id", "=", product.product_tmpl_id.id),
            ("product_id", "=", product.id),
            ("applied_on", "=", "0_product_variant"),
        ])

    def _create_variant_product(self):
        attribute = self.env["product.attribute"].create({
            "name": "Matrix Size",
            "value_ids": [
                Command.create({"name": "S"}),
                Command.create({"name": "M"}),
            ],
        })
        return self.ProductTemplate.create({
            "name": "Customer Type Variant Product",
            "sale_ok": True,
            "type": "consu",
            "list_price": 100.0,
            "attribute_line_ids": [
                Command.create({
                    "attribute_id": attribute.id,
                    "value_ids": [
                        Command.set(attribute.value_ids.ids),
                    ],
                }),
            ],
        })

    def test_product_summary_shows_all_customer_types_without_prices(self):
        summary = self.product.cc_textile_customer_type_price_summary

        self.assertIn("Retailer", summary)
        self.assertIn("Wholesaler", summary)
        self.assertIn("Base Price", summary)
        self.assertIn("100.00", summary)

    def test_wizard_updates_managed_pricelist_rules_and_summary(self):
        wizard = self._open_wizard()
        self._wizard_line(wizard, self.retailer_type).price_input = "80.50"
        self._wizard_line(wizard, self.wholesaler_type).price_input = "70"

        self.assertEqual(wizard.action_apply(), {"type": "ir.actions.client", "tag": "soft_reload"})

        retailer_rule = self._managed_rule(self.retailer_type)
        wholesaler_rule = self._managed_rule(self.wholesaler_type)
        self.assertEqual(retailer_rule.pricelist_id, self.retailer_pricelist)
        self.assertEqual(retailer_rule.applied_on, "1_product")
        self.assertEqual(retailer_rule.compute_price, "fixed")
        self.assertEqual(retailer_rule.fixed_price, 80.50)
        self.assertEqual(wholesaler_rule.fixed_price, 70.0)
        self.assertEqual(self.retailer_pricelist._get_product_price(self.product.product_variant_id, 1.0), 80.50)

        self.product.invalidate_recordset(["cc_textile_customer_type_price_summary"])
        summary = self.product.cc_textile_customer_type_price_summary
        self.assertIn("Retailer", summary)
        self.assertIn("80.50", summary)
        self.assertIn("Product Price", summary)

    def test_clearing_effective_managed_price_removes_only_managed_rule(self):
        self.product._cc_textile_apply_customer_type_price(self.retailer_type, 80.50)

        wizard = self._open_wizard()
        self._wizard_line(wizard, self.retailer_type).price_input = ""
        wizard.action_apply()

        self.assertFalse(self._managed_rule(self.retailer_type))

    def test_manual_pricelist_change_is_reflected_in_table_and_wizard(self):
        manual_rule = self.PricelistItem.create({
            "pricelist_id": self.retailer_pricelist.id,
            "product_tmpl_id": self.product.id,
            "applied_on": "1_product",
            "compute_price": "fixed",
            "fixed_price": 77.0,
        })

        summary = self.product.cc_textile_customer_type_price_summary
        wizard = self._open_wizard()

        self.assertIn("77.00", summary)
        self.assertEqual(self._wizard_line(wizard, self.retailer_type).price_input, "77.00")

        manual_rule.fixed_price = 79.0
        self.product.invalidate_recordset(["cc_textile_customer_type_price_summary"])
        summary = self.product.cc_textile_customer_type_price_summary
        wizard = self._open_wizard()

        self.assertIn("79.00", summary)
        self.assertEqual(self._wizard_line(wizard, self.retailer_type).price_input, "79.00")

    def test_wizard_updates_exact_manual_pricelist_rule(self):
        manual_rule = self.PricelistItem.create({
            "pricelist_id": self.retailer_pricelist.id,
            "product_tmpl_id": self.product.id,
            "applied_on": "1_product",
            "compute_price": "fixed",
            "fixed_price": 77.0,
        })

        wizard = self._open_wizard()
        self._wizard_line(wizard, self.retailer_type).price_input = "72"
        wizard.action_apply()

        self.assertEqual(manual_rule.fixed_price, 72.0)
        self.assertTrue(manual_rule.cc_textile_customer_type_price_managed)
        self.assertEqual(manual_rule.cc_textile_customer_type_id, self.retailer_type)

    def test_product_level_price_applies_to_variants(self):
        product = self._create_variant_product()
        product._cc_textile_apply_customer_type_price(self.retailer_type, 88.0)

        for variant in product.product_variant_ids:
            self.assertEqual(self.retailer_pricelist._get_product_price(variant, 1.0), 88.0)

    def test_variant_action_overrides_template_price_only_when_set(self):
        variant = self.product.product_variant_id
        self.product._cc_textile_apply_customer_type_price(self.retailer_type, 80.0)

        wizard = self._open_variant_wizard(variant)
        retailer_line = self._wizard_line(wizard, self.retailer_type)
        self.assertEqual(retailer_line.price_input, "80.00")
        self.assertIn("Product Price", retailer_line.status)
        self.assertIn("80.00", variant.cc_textile_customer_type_price_summary)

        retailer_line.price_input = "75"
        wizard.action_apply()

        variant_rule = self._managed_variant_rule(variant, self.retailer_type)
        template_rule = self._managed_rule(self.retailer_type)
        self.assertEqual(variant_rule.fixed_price, 75.0)
        self.assertEqual(template_rule.fixed_price, 80.0)
        self.assertEqual(self.retailer_pricelist._get_product_price(variant, 1.0), 75.0)

    def test_unchanged_inherited_variant_price_does_not_create_override(self):
        variant = self.product.product_variant_id
        self.product._cc_textile_apply_customer_type_price(self.retailer_type, 80.0)

        wizard = self._open_variant_wizard(variant)
        wizard.action_apply()

        self.assertFalse(self._managed_variant_rule(variant, self.retailer_type))
        self.assertEqual(self.retailer_pricelist._get_product_price(variant, 1.0), 80.0)

    def test_template_change_does_not_affect_variant_override(self):
        product = self._create_variant_product()
        first_variant, second_variant = product.product_variant_ids[:2]
        product._cc_textile_apply_customer_type_price(self.retailer_type, 80.0)

        wizard = self._open_variant_wizard(first_variant)
        self._wizard_line(wizard, self.retailer_type).price_input = "75"
        wizard.action_apply()
        product._cc_textile_apply_customer_type_price(self.retailer_type, 90.0)

        self.assertEqual(self.retailer_pricelist._get_product_price(first_variant, 1.0), 75.0)
        self.assertEqual(self.retailer_pricelist._get_product_price(second_variant, 1.0), 90.0)

    def test_variant_clear_keeps_template_price(self):
        variant = self.product.product_variant_id
        self.product._cc_textile_apply_customer_type_price(self.retailer_type, 80.0)
        variant._cc_textile_apply_customer_type_price(self.retailer_type, 75.0)

        wizard = self._open_variant_wizard(variant)
        self._wizard_line(wizard, self.retailer_type).price_input = ""
        wizard.action_apply()

        self.assertFalse(self._managed_variant_rule(variant, self.retailer_type))
        self.assertEqual(self._managed_rule(self.retailer_type).fixed_price, 80.0)
        self.assertEqual(self.retailer_pricelist._get_product_price(variant, 1.0), 80.0)

    def test_variant_matrix_shows_effective_prices_for_all_variants_and_customer_types(self):
        product = self._create_variant_product()
        product._cc_textile_apply_customer_type_price(self.retailer_type, 80.0)

        wizard = self._open_variant_matrix_wizard(product)

        customer_type_column_ids = {column["customer_type_id"] for column in wizard.matrix_data["columns"]}
        self.assertIn(self.retailer_type.id, customer_type_column_ids)
        self.assertIn(self.wholesaler_type.id, customer_type_column_ids)
        self.assertEqual(
            {row["product_id"] for row in wizard.matrix_data["rows"]},
            set(product.product_variant_ids.ids),
        )
        for variant in product.product_variant_ids:
            cell = self._matrix_cell(wizard, variant, self.retailer_type)
            self.assertEqual(cell["price_input"], "80.00")
            self.assertEqual(cell["status_key"], "product_price")

    def test_variant_matrix_updates_only_changed_variant_customer_type_cells(self):
        product = self._create_variant_product()
        first_variant, second_variant = product.product_variant_ids[:2]
        product._cc_textile_apply_customer_type_price(self.retailer_type, 80.0)

        wizard = self._open_variant_matrix_wizard(product)
        self._update_matrix_cell(wizard, first_variant, self.retailer_type, "75")
        wizard.action_apply()

        self.assertEqual(self._managed_variant_rule(first_variant, self.retailer_type).fixed_price, 75.0)
        self.assertFalse(self._managed_variant_rule(second_variant, self.retailer_type))
        self.assertEqual(self.retailer_pricelist._get_product_price(first_variant, 1.0), 75.0)
        self.assertEqual(self.retailer_pricelist._get_product_price(second_variant, 1.0), 80.0)

    def test_variant_matrix_reflects_manual_variant_pricelist_changes(self):
        product = self._create_variant_product()
        first_variant = product.product_variant_ids[:1]
        manual_rule = self.PricelistItem.create({
            "pricelist_id": self.retailer_pricelist.id,
            "product_tmpl_id": product.id,
            "product_id": first_variant.id,
            "applied_on": "0_product_variant",
            "compute_price": "fixed",
            "fixed_price": 73.0,
        })

        wizard = self._open_variant_matrix_wizard(product)
        self.assertEqual(self._matrix_cell(wizard, first_variant, self.retailer_type)["price_input"], "73.00")
        self.assertEqual(self._matrix_cell(wizard, first_variant, self.retailer_type)["status_key"], "variant_price")

        manual_rule.fixed_price = 74.0
        wizard = self._open_variant_matrix_wizard(product)
        self.assertEqual(self._matrix_cell(wizard, first_variant, self.retailer_type)["price_input"], "74.00")

    def test_variant_matrix_clear_removes_managed_variant_override(self):
        product = self._create_variant_product()
        first_variant = product.product_variant_ids[:1]
        product._cc_textile_apply_customer_type_price(self.retailer_type, 80.0)
        first_variant._cc_textile_apply_customer_type_price(self.retailer_type, 75.0)

        wizard = self._open_variant_matrix_wizard(product)
        self._update_matrix_cell(wizard, first_variant, self.retailer_type, "")
        wizard.action_apply()

        self.assertFalse(self._managed_variant_rule(first_variant, self.retailer_type))
        self.assertEqual(self.retailer_pricelist._get_product_price(first_variant, 1.0), 80.0)
