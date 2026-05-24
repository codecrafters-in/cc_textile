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
        })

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
