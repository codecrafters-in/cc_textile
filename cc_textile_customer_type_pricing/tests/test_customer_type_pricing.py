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

    def _wizard_line(self, wizard, customer_type):
        return wizard.line_ids.filtered(lambda line: line.customer_type_id == customer_type)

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

    def test_product_summary_shows_all_customer_types_without_prices(self):
        summary = self.product.cc_textile_customer_type_price_summary

        self.assertIn("Retailer", summary)
        self.assertIn("Wholesaler", summary)
        self.assertIn("Not Set", summary)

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
        self.assertIn("Set", summary)

    def test_clearing_price_removes_only_managed_rule(self):
        self.product._cc_textile_apply_customer_type_price(self.retailer_type, 80.50)
        manual_rule = self.PricelistItem.create({
            "pricelist_id": self.retailer_pricelist.id,
            "product_tmpl_id": self.product.id,
            "applied_on": "1_product",
            "compute_price": "fixed",
            "fixed_price": 60.0,
        })

        wizard = self._open_wizard()
        self._wizard_line(wizard, self.retailer_type).price_input = ""
        wizard.action_apply()

        self.assertFalse(self._managed_rule(self.retailer_type))
        self.assertTrue(manual_rule.exists())

    def test_product_level_price_applies_to_variants(self):
        attribute = self.env["product.attribute"].create({
            "name": "Matrix Size",
            "value_ids": [
                Command.create({"name": "S"}),
                Command.create({"name": "M"}),
            ],
        })
        product = self.ProductTemplate.create({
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
        product._cc_textile_apply_customer_type_price(self.retailer_type, 88.0)

        for variant in product.product_variant_ids:
            self.assertEqual(self.retailer_pricelist._get_product_price(variant, 1.0), 88.0)

    def test_variant_action_overrides_template_price_only_when_set(self):
        variant = self.product.product_variant_id
        self.product._cc_textile_apply_customer_type_price(self.retailer_type, 80.0)

        wizard = self._open_variant_wizard(variant)
        retailer_line = self._wizard_line(wizard, self.retailer_type)
        self.assertFalse(retailer_line.price_input)
        self.assertIn("Inherited", retailer_line.status)
        self.assertIn("80.00", variant.cc_textile_customer_type_price_summary)

        retailer_line.price_input = "75"
        wizard.action_apply()

        variant_rule = self._managed_variant_rule(variant, self.retailer_type)
        template_rule = self._managed_rule(self.retailer_type)
        self.assertEqual(variant_rule.fixed_price, 75.0)
        self.assertEqual(template_rule.fixed_price, 80.0)
        self.assertEqual(self.retailer_pricelist._get_product_price(variant, 1.0), 75.0)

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
