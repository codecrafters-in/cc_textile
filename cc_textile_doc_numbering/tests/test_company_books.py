from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestCompanyBooks(AccountTestInvoicingCommon):
    """A branch gets journals and numbering of its own, never its parent's."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root_company = cls.company_data["company"]
        cls.branch_company = cls.env["res.company"].create(
            {"name": "Books Branch", "parent_id": cls.root_company.id, "cc_doc_code": "BB"}
        )
        cls.env.user.company_ids = [Command.link(cls.branch_company.id)]
        cls.partner = cls.env["res.partner"].create({"name": "Books Partner"})
        cls.partner.with_company(cls.branch_company).write({
            "property_account_receivable_id": cls.company_data["default_account_receivable"].id,
            "property_account_payable_id": cls.company_data["default_account_payable"].id,
        })
        cls.payment_term = cls.env.ref("account.account_payment_term_immediate")
        cls.product = cls.env["product.product"].create({"name": "Books Product", "type": "consu"})
        cls.journals = cls.branch_company._cc_setup_company_books()

    def _invoice(self, company, **values):
        return self.env["account.move"].with_company(company).create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "company_id": company.id,
            "invoice_date": fields.Date.to_date("2026-06-15"),
            "invoice_payment_term_id": self.payment_term.id,
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": 100.0,
                "tax_ids": [Command.clear()],
            })],
            **values,
        })

    def test_branch_gets_its_own_journals(self):
        by_type = {journal.type: journal for journal in self.journals}
        self.assertEqual(set(by_type), {"sale", "purchase", "general", "cash"})
        self.assertEqual(
            {journal.code for journal in self.journals}, {"BBS", "BBP", "BBM", "BBC"}
        )
        self.assertEqual(self.journals.company_id, self.branch_company)
        self.assertTrue(by_type["sale"].refund_sequence)
        self.assertEqual(
            by_type["sale"].default_account_id, self.company_data["default_journal_sale"].default_account_id
        )
        self.assertEqual(
            by_type["purchase"].default_account_id,
            self.company_data["default_journal_purchase"].default_account_id,
        )
        # The cash journal books into a liquidity account of the branch itself.
        self.assertEqual(by_type["cash"].default_account_id.account_type, "asset_cash")
        self.assertIn(self.branch_company, by_type["cash"].default_account_id.company_ids)

    def test_sibling_branches_get_distinct_cash_accounts(self):
        sibling = self.env["res.company"].create(
            {"name": "Books Sibling", "parent_id": self.root_company.id, "cc_doc_code": "BS"}
        )
        sibling_cash = sibling._cc_setup_company_books().filtered(lambda journal: journal.type == "cash")
        own_cash = self.journals.filtered(lambda journal: journal.type == "cash")
        root = self.root_company
        self.assertNotEqual(
            sibling_cash.default_account_id.with_company(root).code,
            own_cash.default_account_id.with_company(root).code,
        )

    def test_branch_inherits_parent_settings_it_lacks(self):
        rounding = self.env["account.cash.rounding"].create({
            "name": "Books Rounding",
            "rounding": 1.0,
            "rounding_method": "HALF-UP",
            "profit_account_id": self.company_data["default_account_revenue"].id,
            "loss_account_id": self.company_data["default_account_expense"].id,
        })
        sibling = self.env["res.company"].create(
            {"name": "Books Rounding Branch", "parent_id": self.root_company.id, "cc_doc_code": "BR"}
        )
        self.assertFalse(rounding.with_company(sibling).profit_account_id)
        sibling._cc_setup_company_books()
        self.assertEqual(rounding.with_company(sibling).profit_account_id, self.company_data["default_account_revenue"])
        self.assertEqual(rounding.with_company(sibling).loss_account_id, self.company_data["default_account_expense"])
        # A value the branch set itself is kept.
        rounding.with_company(sibling).profit_account_id = self.company_data["default_account_expense"]
        sibling._cc_setup_company_books()
        self.assertEqual(rounding.with_company(sibling).profit_account_id, self.company_data["default_account_expense"])

    def test_setup_is_idempotent(self):
        self.assertEqual(self.branch_company._cc_setup_company_books(), self.journals)

    def test_branch_invoice_uses_own_journal_and_series(self):
        invoice = self._invoice(self.branch_company)
        self.assertEqual(invoice.journal_id.code, "BBS")
        invoice.action_post()
        self.assertTrue(invoice.name.startswith("BBS/"))
        # The parent keeps invoicing in its own journal, untouched.
        parent_invoice = self._invoice(self.root_company)
        self.assertEqual(parent_invoice.journal_id, self.company_data["default_journal_sale"])

    def test_branch_invoice_cannot_use_parent_journal(self):
        with self.assertRaises(ValidationError):
            self._invoice(self.branch_company, journal_id=self.company_data["default_journal_sale"].id)

    def test_branch_payment_defaults_to_own_cash_or_bank(self):
        journal = self.env["account.journal"].with_company(self.branch_company).search(
            [*self.env["account.journal"]._check_company_domain(self.branch_company), ("type", "in", ("bank", "cash"))],
            limit=1,
        )
        self.assertEqual(journal.company_id, self.branch_company)

    def test_branch_gets_its_own_document_series(self):
        lines = self.env["cc.doc.sequence"].search([("company_id", "=", self.branch_company.id)])
        self.assertTrue(lines)
        self.assertTrue(all(line.prefix.startswith("BB/") for line in lines))
        order_line = lines.filtered(lambda line: line.doc_type == "sale_order")
        self.assertEqual(order_line.sequence_id.company_id, self.branch_company)
        name = self.env["ir.sequence"].with_company(self.branch_company).next_by_code("sale.order")
        self.assertTrue(name.startswith("BB/SO/"))
        root_name = self.env["ir.sequence"].with_company(self.root_company).next_by_code("sale.order")
        self.assertFalse(root_name.startswith("BB/"))

    def test_journal_numbering_replaces_shared_journal_prefixes(self):
        # The company was created with a code, which configured invoice prefixes
        # for a shared journal; with its own journals those are retired.
        move_lines = self.env["cc.doc.sequence"].with_context(active_test=False).search([
            ("company_id", "=", self.branch_company.id), ("engine", "=", "account_move"),
        ])
        self.assertTrue(move_lines)
        self.assertFalse(any(move_lines.mapped("active")))

    def test_root_company_needs_no_code_and_keeps_its_journals(self):
        sale_journal = self.company_data["default_journal_sale"]
        journals = self.root_company._cc_setup_company_books()
        self.assertIn(sale_journal, journals)
        self.assertEqual(set(journals.mapped("type")), {"sale", "purchase", "general", "cash"})
        self.assertEqual(journals.company_id, self.root_company)
        self.assertFalse(self.env["cc.doc.sequence"].search([("company_id", "=", self.root_company.id)]))

    def test_setup_needs_document_code(self):
        other = self.env["res.company"].create({"name": "No Code Branch", "parent_id": self.root_company.id})
        with self.assertRaises(UserError):
            other._cc_setup_company_books()
