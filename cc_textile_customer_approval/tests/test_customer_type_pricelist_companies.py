from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_customer_approval")
class TestCustomerTypePricelistCompanies(TransactionCase):
    """`property_product_pricelist` stores through the company-dependent
    `specific_property_product_pricelist`, so assigning a customer type in one
    company used to leave every other company on the default pricelist."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env["res.company"].create({"name": "CT Pricing A"})
        cls.company_b = cls.env["res.company"].create({"name": "CT Pricing B"})
        cls.env.user.company_ids = [Command.link(cls.company_a.id), Command.link(cls.company_b.id)]
        cls.currency = cls.env.company.currency_id
        cls.shared_pricelist = cls.env["product.pricelist"].create({
            "name": "CT Shared",
            "company_id": False,
            "currency_id": cls.currency.id,
        })
        cls.customer_type = cls.env["cc.textile.customer.type"].create({
            "name": "CT Shared Type",
            "code": "ct_shared_type",
            "pricelist_id": cls.shared_pricelist.id,
        })

    def test_shared_pricelist_is_stored_for_every_company(self):
        partner = self.env["res.partner"].with_company(self.company_a).create({
            "name": "CT Multi Customer",
            "customer_rank": 1,
        })
        partner.write({"cc_textile_customer_type_id": self.customer_type.id})

        for company in (self.company_a, self.company_b, self.env.company):
            self.assertEqual(
                partner.with_company(company).property_product_pricelist,
                self.shared_pricelist,
                "customer-type pricelist missing in %s" % company.display_name,
            )

    def test_sale_orders_in_any_company_use_the_customer_type_pricelist(self):
        partner = self.env["res.partner"].with_company(self.company_a).create({
            "name": "CT Multi Customer SO",
            "customer_rank": 1,
        })
        partner.write({"cc_textile_customer_type_id": self.customer_type.id})

        for company in (self.company_a, self.company_b):
            order = self.env["sale.order"].with_company(company).create({
                "partner_id": partner.id,
                "company_id": company.id,
            })
            self.assertEqual(
                order.pricelist_id,
                self.shared_pricelist,
                "sale order in %s priced off the wrong list" % company.display_name,
            )

    def test_new_company_is_filled_in_for_existing_customers(self):
        """Adding a branch later must not silently reintroduce the bug."""
        partner = self.env["res.partner"].with_company(self.company_a).create({
            "name": "CT Pre-existing Customer",
            "customer_rank": 1,
        })
        partner.write({"cc_textile_customer_type_id": self.customer_type.id})

        new_branch = self.env["res.company"].create({"name": "CT Pricing C"})
        self.assertEqual(
            partner.with_company(new_branch).property_product_pricelist,
            self.shared_pricelist,
        )

    def test_company_owned_pricelist_stays_in_its_own_company(self):
        """A pricelist belonging to one company must not be stored for the others —
        sale.order.pricelist_id has a check_company domain."""
        owned = self.env["product.pricelist"].create({
            "name": "CT Owned by A",
            "company_id": self.company_a.id,
            "currency_id": self.currency.id,
        })
        customer_type = self.env["cc.textile.customer.type"].create({
            "name": "CT Scoped Type",
            "code": "ct_scoped_type",
            "pricelist_id": owned.id,
        })
        partner = self.env["res.partner"].create({"name": "CT Scoped Customer", "customer_rank": 1})
        partner.write({"cc_textile_customer_type_id": customer_type.id})

        self.assertEqual(partner.with_company(self.company_a).property_product_pricelist, owned)
        self.assertNotEqual(partner.with_company(self.company_b).property_product_pricelist, owned)
