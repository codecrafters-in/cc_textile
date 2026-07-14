from odoo.fields import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_set_customer_type_pricing")
class TestComposerEditCustomerTypePricing(TransactionCase):
    """Composer edit mode: CT prices reload correctly and re-apply on update."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env["cc.textile.bundle.composer"]
        cls.retailer_type = cls.env.ref("cc_textile_customer_approval.customer_type_retailer")
        cls.wholesaler_type = cls.env.ref("cc_textile_customer_approval.customer_type_wholesaler")
        cls.retailer_type.pricelist_id = cls.env["product.pricelist"].create(
            {"name": "Composer Edit Retailer"}
        )
        cls.wholesaler_type.pricelist_id = cls.env["product.pricelist"].create(
            {"name": "Composer Edit Wholesaler"}
        )
        cls.colour = cls.env["product.attribute"].create({
            "name": "CTE Colour",
            "display_type": "color",
            "create_variant": "always",
            "sequence": -100,
            "value_ids": [Command.create({"name": "CTE Red"})],
        })
        cls.size = cls.env["product.attribute"].create({
            "name": "Size",
            "create_variant": "always",
            "sequence": -100,
            "value_ids": [Command.create({"name": "CTE M"})],
        })

    def _create_bundle(self):
        action = self.composer.composer_create({
            "bundle_name": "CTE Bundle",
            "bundle_price": 500,
            "bundle_ct_prices": {
                str(self.retailer_type.id): 450,
                str(self.wholesaler_type.id): 390,
            },
            "sets": [{
                "mode": "new", "set_name": "CTE Set", "set_price": 500, "quantity": 1,
                "set_ct_prices": {str(self.retailer_type.id): 450},
                "components": [{
                    "role_name": "Kurti",
                    "garment_name": "CTE Kurti",
                    "colour_value_id": self.colour.value_ids[:1].id,
                    "size_value_id": self.size.value_ids[:1].id,
                    "price": 500,
                    "ct_prices": {str(self.retailer_type.id): 450},
                    "quantity": 1,
                    "on_hand_qty": "",
                }],
            }],
        })
        return self.env["product.template"].browse(action["res_id"]).cc_textile_bundle_id

    def _managed_rule(self, template, customer_type):
        return self.env["product.pricelist.item"].search([
            ("pricelist_id", "=", customer_type.pricelist_id.id),
            ("cc_textile_customer_type_id", "=", customer_type.id),
            ("cc_textile_customer_type_price_managed", "=", True),
            ("product_tmpl_id", "=", template.id),
        ])

    def test_edit_state_carries_ct_prices(self):
        bundle = self._create_bundle()
        state = self.composer.composer_load({"bundle_id": bundle.id})["edit"]
        self.assertEqual(
            state["bundle_ct_prices"][self.retailer_type.id], 450,
            "edit reload must surface the stored retailer price",
        )
        self.assertEqual(state["bundle_ct_prices"][self.wholesaler_type.id], 390)
        set_row = state["sets"][0]
        self.assertEqual(set_row["set_ct_prices"][self.retailer_type.id], 450)

    def test_update_reapplies_ct_rules(self):
        bundle = self._create_bundle()
        state = self.composer.composer_load({"bundle_id": bundle.id})["edit"]
        set_row = state["sets"][0]
        component = dict(set_row["components"][0])
        component["ct_prices"] = {str(self.retailer_type.id): 470}

        self.composer.composer_update(bundle.id, {
            "bundle_name": "CTE Bundle",
            "bundle_price": 520,
            "bundle_ct_prices": {str(self.retailer_type.id): 470},
            "sets": [{
                "mode": "edit",
                "set_bundle_id": set_row["set_bundle_id"],
                "set_name": set_row["set_name"],
                "set_price": 520,
                "set_ct_prices": {str(self.retailer_type.id): 470},
                "quantity": 1,
                "components": [component],
            }],
        })

        bundle_rule = self._managed_rule(bundle.product_tmpl_id, self.retailer_type)
        self.assertEqual(len(bundle_rule), 1, "rule must be updated in place, not duplicated")
        self.assertEqual(bundle_rule.fixed_price, 470)

        untouched = self._managed_rule(bundle.product_tmpl_id, self.wholesaler_type)
        self.assertEqual(untouched.fixed_price, 390,
                         "types not sent in the update payload keep their price")
