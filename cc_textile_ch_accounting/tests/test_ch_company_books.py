from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "cc_textile_ch_accounting")
class TestChCompanyBooks(TransactionCase):
    """Each company of a tree keeps its own books: a branch's WT and CH documents,
    entries, commissions and dues never mix with its parent's."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root = cls.env.company
        cls.root_books = cls.root._cc_ch_books()
        cls.branch = cls.env["res.company"].create({
            "name": "CH Branch",
            "parent_id": cls.root.id,
            "cc_doc_code": "CB",
        })
        cls.env.user.write({
            "company_ids": [Command.link(cls.branch.id)],
            "group_ids": [
                Command.link(cls.env.ref("cc_textile_ch_accounting.group_ch_accounts").id),
                Command.link(cls.env.ref("cc_textile_small_bills.group_small_bills_enabled").id),
                Command.link(cls.env.ref("cc_textile_agent_commission.group_agent_commission_enabled").id),
                Command.link(cls.env.ref("sales_team.group_sale_manager").id),
            ],
        })
        cls.journals = cls.branch._cc_setup_company_books()
        cls.branch_books = cls.branch._cc_ch_books()

        cls.agent = cls.env["cc.textile.agent"].create({
            "partner_id": cls.env["res.partner"].create({"name": "Books Agent"}).id,
            "default_commission_percent": 2.0,
        })
        cls.partner = cls.env["res.partner"].create({
            "name": "Books Customer",
            "cc_textile_agent_id": cls.agent.id,
        })
        receivable = cls.env["account.account"].search(
            [("account_type", "=", "asset_receivable"), ("cc_textile_is_kachha", "=", False)], limit=1
        )
        cls.partner.with_company(cls.branch).property_account_receivable_id = receivable
        cls.product = cls.env["product.product"].create({
            "name": "Books Service",
            "type": "service",
            "invoice_policy": "order",
            "lst_price": 1000.0,
            "taxes_id": [Command.clear()],
        })

    def _ch_bill(self, company, ch_percent=40.0, total=1000.0):
        order = self.env["sale.order"].with_company(company).create({
            "company_id": company.id,
            "partner_id": self.partner.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1.0,
                "price_unit": total,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        order.cc_textile_small_bill_discount = ch_percent
        invoice = order.with_company(company)._create_invoices()
        invoice.invoice_date = "2026-05-01"
        invoice.action_post()
        return invoice, invoice.cc_textile_small_invoice_ids

    def test_branch_has_its_own_ch_journals_and_money_accounts(self):
        books = self.branch_books
        self.assertEqual(books, self.branch)
        codes = {
            books.cc_ch_sale_journal_id.code, books.cc_ch_purchase_journal_id.code,
            books.cc_ch_cash_journal_id.code, books.cc_ch_bank_journal_id.code, books.cc_ch_misc_journal_id.code,
        }
        self.assertEqual(codes, {"CCHS", "CCHP", "CCHC", "CCHB", "CCHM"})
        ch_journals = books.cc_ch_sale_journal_id | books.cc_ch_cash_journal_id | books.cc_ch_bank_journal_id
        self.assertEqual(ch_journals.company_id, self.branch)
        self.assertTrue(all(ch_journals.mapped("cc_textile_is_kachha")))
        # Cash in hand and bank are the branch's own money...
        self.assertNotEqual(books.cc_ch_cash_account_id, self.root_books.cc_ch_cash_account_id)
        self.assertEqual(books.cc_ch_cash_account_id.company_ids, self.branch)
        self.assertEqual(books.cc_ch_cash_journal_id.default_account_id, books.cc_ch_cash_account_id)
        # ...the rest of the CH chart is shared, like the WT chart.
        self.assertEqual(books.cc_ch_receivable_account_id, self.root_books.cc_ch_receivable_account_id)
        self.assertEqual(books.cc_ch_income_account_id, self.root_books.cc_ch_income_account_id)
        # The regular cash journal is not mistaken for a CH one.
        self.assertFalse(self.journals.filtered("cc_textile_is_kachha"))

    def test_branch_documents_stay_in_branch_books(self):
        invoice, bill = self._ch_bill(self.branch)
        self.assertEqual(invoice.company_id, self.branch)
        self.assertEqual(invoice.journal_id.company_id, self.branch)
        self.assertEqual(bill.company_id, self.branch)
        self.assertEqual(bill.cc_ch_move_id.journal_id, self.branch_books.cc_ch_sale_journal_id)
        self.assertEqual(bill.cc_ch_move_id.company_id, self.branch)
        self.assertEqual(bill.line_ids.company_id, self.branch)
        commission = self.env["cc.textile.agent.commission.line"].search([("account_move_id", "=", invoice.id)])
        self.assertEqual(len(commission), 2)
        self.assertEqual(commission.company_id, self.branch)

        root_invoice, root_bill = self._ch_bill(self.root)
        self.assertEqual(root_bill.cc_ch_move_id.journal_id, self.root_books.cc_ch_sale_journal_id)
        self.assertNotEqual(root_invoice.journal_id, invoice.journal_id)

    def test_branch_user_sees_only_branch_records(self):
        _invoice, branch_bill = self._ch_bill(self.branch)
        _root_invoice, root_bill = self._ch_bill(self.root)
        user = new_test_user(
            self.env,
            login="cc_branch_only_user",
            groups="sales_team.group_sale_manager,account.group_account_invoice,"
            "cc_textile_small_bills.group_small_bills_enabled,"
            "cc_textile_agent_commission.group_agent_commission_enabled,"
            "cc_textile_ch_accounting.group_ch_accounts",
            company_id=self.branch.id,
            company_ids=[Command.set(self.branch.ids)],
        )
        env = self.env(user=user, context={"allowed_company_ids": self.branch.ids})
        bills = env["cc.textile.small.invoice"].search([("id", "in", (branch_bill | root_bill).ids)])
        self.assertEqual(bills.ids, branch_bill.ids)
        lines = env["cc.textile.small.invoice.line"].search([("small_invoice_id", "in", (branch_bill | root_bill).ids)])
        self.assertEqual(lines.small_invoice_id.ids, branch_bill.ids)
        commissions = env["cc.textile.agent.commission.line"].search([("agent_id", "=", self.agent.id)])
        self.assertEqual(commissions.company_id, self.branch)
        ch_moves = env["account.move"].search([("id", "in", (branch_bill | root_bill).cc_ch_move_id.ids)])
        self.assertEqual(ch_moves, branch_bill.cc_ch_move_id)

    def test_dues_and_agent_totals_follow_the_companies_in_use(self):
        self._ch_bill(self.branch, ch_percent=40.0, total=1000.0)
        self._ch_bill(self.root, ch_percent=50.0, total=2000.0)
        branch_env = self.env(context={"allowed_company_ids": self.branch.ids})
        root_env = self.env(context={"allowed_company_ids": self.root.ids})
        self.assertEqual(self.partner.with_env(branch_env).cc_ch_receivable, 400.0)
        self.assertEqual(self.partner.with_env(root_env).cc_ch_receivable, 1000.0)
        self.assertEqual(self.partner.with_env(branch_env).credit, 600.0)
        self.assertEqual(self.partner.with_env(root_env).credit, 1000.0)
        self.assertEqual(self.agent.with_env(branch_env).amount_expected, 20.0)
        self.assertEqual(self.agent.with_env(root_env).amount_expected, 40.0)

    def test_receipt_only_settles_its_own_company_bills(self):
        _invoice, branch_bill = self._ch_bill(self.branch)
        self._ch_bill(self.root)
        domain = self.env["account.move.line"]._cc_ch_open_lines_domain(self.partner, "customer", self.branch)
        open_lines = self.env["account.move.line"].search(domain)
        self.assertEqual(open_lines.cc_ch_small_invoice_id, branch_bill)

    def test_ch_numbering_is_per_company(self):
        self.assertTrue(
            self.env["ir.sequence"].with_company(self.branch).next_by_code("cc.textile.ch.receipt.customer").startswith("CB/CHR/")
        )
        self.assertFalse(
            self.env["ir.sequence"].with_company(self.root).next_by_code("cc.textile.ch.receipt.customer").startswith("CB/")
        )

    def test_ledgers_filter_branch_journals_too(self):
        pakka = self.env["account.journal.group"].search(
            [("cc_ch_role", "=", "pakka"), ("company_id", "=", self.root.id)]
        )
        self.assertIn(self.branch_books.cc_ch_sale_journal_id, pakka.excluded_journal_ids)
        kachha = self.env["account.journal.group"].search(
            [("cc_ch_role", "=", "kachha"), ("company_id", "=", self.root.id)]
        )
        self.assertIn(self.journals.filtered(lambda journal: journal.type == "sale"), kachha.excluded_journal_ids)
