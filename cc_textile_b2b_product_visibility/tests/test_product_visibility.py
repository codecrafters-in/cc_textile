import json

from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.website_sale.tests.common import MockRequest, WebsiteSaleCommon


@tagged("post_install", "-at_install", "cc_textile_b2b_product_visibility")
class TestB2BProductVisibility(WebsiteSaleCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.retailer_type = cls.env.ref("cc_textile_customer_approval.customer_type_retailer")
        cls.wholesaler_type = cls.env.ref("cc_textile_customer_approval.customer_type_wholesaler")
        cls.vip_type = cls.env.ref("cc_textile_customer_approval.customer_type_vip")
        cls.all_customer_types = cls.retailer_type | cls.wholesaler_type | cls.vip_type
        cls.india = cls.env.ref("base.in")
        cls.gujarat = cls.env.ref("base.state_in_gj")
        cls.maharashtra = cls.env.ref("base.state_in_mh")

        cls.retailer_user = cls._create_approved_portal_user(
            "cc_textile_retailer_user",
            cls.retailer_type,
            cls.gujarat,
        )
        cls.wholesaler_user = cls._create_approved_portal_user(
            "cc_textile_wholesaler_user",
            cls.wholesaler_type,
            cls.maharashtra,
        )

    @classmethod
    def _create_approved_portal_user(cls, login, customer_type, state):
        user = new_test_user(
            cls.env,
            login=login,
            groups="base.group_portal",
            password="password",
        )
        user.partner_id.write({
            "cc_textile_customer_type_id": customer_type.id,
            "cc_textile_approval_state": "approved",
            "cc_textile_details_submitted": True,
            "country_id": state.country_id.id,
            "state_id": state.id,
        })
        return user

    @classmethod
    def _create_visible_product(cls, name, customer_types=None, states=None, **values):
        product_values = {
            "name": name,
            "sale_ok": True,
            "website_published": True,
            "list_price": 100.0,
            **values,
        }
        if customer_types is not None:
            product_values["cc_textile_visible_customer_type_ids"] = [
                Command.set(customer_types.ids)
            ]
        if states is not None:
            product_values["cc_textile_visible_state_ids"] = [
                Command.set(states.ids)
            ]
        return cls.env["product.template"].create(product_values)

    def test_new_product_defaults_to_all_customer_types(self):
        product = self._create_visible_product("Default Role Product")

        self.assertEqual(
            set(product.cc_textile_visible_customer_type_ids.ids),
            set(self.all_customer_types.ids),
            "New products should default to all active customer types.",
        )
        self.assertFalse(
            product.cc_textile_visible_state_ids,
            "New products should default to all states by leaving the state field empty.",
        )
        self.assertEqual(product.cc_textile_visibility_country_id, self.india)

    def test_state_visibility_all_states_and_restricted_state(self):
        all_state_product = self._create_visible_product(
            "All State Product",
            self.all_customer_types,
        )
        maharashtra_product = self._create_visible_product(
            "Maharashtra Product",
            self.all_customer_types,
            self.maharashtra,
        )

        retailer_domain = self.website.with_user(self.retailer_user).sale_product_domain()
        wholesaler_domain = self.website.with_user(self.wholesaler_user).sale_product_domain()

        retailer_products = self.env["product.template"].with_user(self.retailer_user).search(retailer_domain)
        wholesaler_products = self.env["product.template"].with_user(self.wholesaler_user).search(wholesaler_domain)

        self.assertIn(all_state_product, retailer_products)
        self.assertNotIn(maharashtra_product, retailer_products)
        self.assertIn(maharashtra_product, wholesaler_products)

    def test_shop_domain_and_add_to_cart_respect_customer_type(self):
        product = self._create_visible_product(
            "Wholesale Only Product",
            self.wholesaler_type,
        )

        retailer_domain = self.website.with_user(self.retailer_user).sale_product_domain()
        wholesaler_domain = self.website.with_user(self.wholesaler_user).sale_product_domain()

        self.assertNotIn(
            product,
            self.env["product.template"].with_user(self.retailer_user).search(retailer_domain),
        )
        self.assertIn(
            product,
            self.env["product.template"].with_user(self.wholesaler_user).search(wholesaler_domain),
        )

        with MockRequest(
            self.env(user=self.retailer_user),
            website=self.website,
        ):
            self.assertFalse(product.product_variant_id._is_add_to_cart_allowed())

        with MockRequest(
            self.env(user=self.wholesaler_user),
            website=self.website,
        ):
            self.assertTrue(product.product_variant_id._is_add_to_cart_allowed())

    def test_cart_cleanup_removes_hidden_lines_and_refreshes_badge_quantity(self):
        product = self._create_visible_product(
            "Retail Cart Product",
            self.retailer_type,
            self.gujarat,
        )
        order = self.env["sale.order"].create({
            "partner_id": self.retailer_user.partner_id.id,
            "website_id": self.website.id,
            "order_line": [
                Command.create({
                    "product_id": product.product_variant_id.id,
                    "product_uom_qty": 3.0,
                }),
            ],
        })
        product.cc_textile_visible_state_ids = self.maharashtra

        with MockRequest(
            self.env(user=self.retailer_user),
            website=self.website,
            sale_order_id=order.id,
        ) as request:
            removed = order.sudo()._cc_textile_remove_unavailable_visibility_lines()

            self.assertTrue(removed)
            self.assertFalse(order.order_line)
            self.assertEqual(request.session["website_sale_cart_quantity"], 0)

    def test_set_selector_filters_hidden_options_and_attribute_values(self):
        size_attribute = self.env["product.attribute"].create({"name": "Test Size"})
        size_m, size_l = self.env["product.attribute.value"].create([
            {"name": "M", "attribute_id": size_attribute.id},
            {"name": "L", "attribute_id": size_attribute.id},
        ])
        retail_option_product = self._create_visible_product(
            "Retail Set Option",
            self.retailer_type,
            self.gujarat,
        )
        wholesale_option_product = self._create_visible_product(
            "Wholesale Set Option",
            self.retailer_type | self.wholesaler_type,
            self.maharashtra,
        )
        combo = self.env["product.combo"].create({
            "name": "Role Filter Combo",
            "combo_item_ids": [
                Command.create({
                    "product_id": retail_option_product.product_variant_id.id,
                }),
                Command.create({
                    "product_id": wholesale_option_product.product_variant_id.id,
                }),
            ],
        })
        set_product = self._create_visible_product(
            "Role Filter Set",
            self.all_customer_types,
            type="combo",
            combo_ids=[Command.set(combo.ids)],
        )
        textile_set = self.env["cc.textile.set"].create({
            "name": "Role Filter Set",
            "code": "ROLE-FILTER-SET",
            "product_tmpl_id": set_product.id,
            "combo_id": combo.id,
            "matching_attribute_ids": [Command.set(size_attribute.ids)],
            "option_ids": [
                Command.create({
                    "name": "Size: M",
                    "option_key": json.dumps({str(size_attribute.id): size_m.id}),
                    "product_tmpl_id": retail_option_product.id,
                    "product_id": retail_option_product.product_variant_id.id,
                }),
                Command.create({
                    "name": "Size: L",
                    "option_key": json.dumps({str(size_attribute.id): size_l.id}),
                    "product_tmpl_id": wholesale_option_product.id,
                    "product_id": wholesale_option_product.product_variant_id.id,
                }),
            ],
        })

        with MockRequest(
            self.env(user=self.retailer_user),
            website=self.website,
        ):
            selector_data = textile_set._cc_textile_get_website_selector_data()

        self.assertEqual(
            [option["name"] for option in selector_data["options"]],
            ["Size: M"],
        )
        self.assertEqual(
            [value["name"] for value in selector_data["attributes"][0]["values"]],
            ["M"],
        )

    def test_variant_rpc_guard_blocks_hidden_product(self):
        product = self._create_visible_product(
            "Hidden Variant RPC Product",
            self.wholesaler_type,
        )
        controller = __import__(
            "odoo.addons.cc_textile_b2b_product_visibility.controllers.main",
            fromlist=["WebsiteSaleVariantB2BProductVisibility"],
        ).WebsiteSaleVariantB2BProductVisibility()

        with MockRequest(
            self.env(user=self.retailer_user),
            website=self.website,
        ), self.assertRaises(UserError):
            controller._cc_textile_check_product_template_visibility(product.id)
