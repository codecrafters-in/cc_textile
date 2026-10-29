from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval


@tagged("post_install", "-at_install", "cc_textile_ch_accounting")
class TestChBooks(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.books = cls.company._cc_ch_books()
        cls.partner = cls.env["res.partner"].create({"name": "CH Books Customer"})
        cls.vendor = cls.env["res.partner"].create({"name": "CH Books Vendor", "supplier_rank": 1})
        ch_group = cls.env.ref("cc_textile_ch_accounting.group_ch_accounts")
        cls.env.user.write({"group_ids": [
            Command.link(ch_group.id),
            Command.link(cls.env.ref("cc_textile_small_bills.group_small_bills_enabled").id),
            Command.link(cls.env.ref("cc_textile_purchase_small_bills.group_purchase_small_bills_enabled").id),
            Command.link(cls.env.ref("sales_team.group_sale_manager").id),
            Command.link(cls.env.ref("purchase.group_purchase_manager").id),
        ]})
        cls.salesman = new_test_user(
            cls.env,
            login="cc_ch_books_salesman",
            groups="sales_team.group_sale_salesman,account.group_account_invoice",
            name="CH Books Salesman",
        )
        cls.env.registry.clear_cache("groups")
        cls.product = cls.env["product.product"].create({
            "name": "CH Books Product",
            "sale_ok": True,
            "is_storable": True,
            "invoice_policy": "order",
            "lst_price": 1000.0,
            "taxes_id": [Command.clear()],
        })
        warehouse = cls.env.user._get_default_warehouse_id()
        cls.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": cls.product.id,
            "inventory_quantity": 100.0,
            "location_id": warehouse.lot_stock_id.id,
        }).action_apply_inventory()
        cls.discount = cls.env.ref("cc_textile_small_bills.deduction_type_discount")
        cls.vatav = cls.env.ref("cc_textile_ch_accounting.deduction_type_vatav")
        cls.kasar = cls.env.ref("cc_textile_ch_accounting.deduction_type_kasar")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _ch_bill(self, ch_amount=400.0, total=1000.0, date="2026-05-01"):
        """Sell for `total`, of which `ch_amount` goes to the CH bill; post the WT invoice."""
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1.0,
                "price_unit": total,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        order.cc_textile_small_bill_discount = ch_amount / total * 100.0
        invoice = order._create_invoices()
        invoice.invoice_date = date
        if "cc_textile_lr_no" in invoice._fields and not invoice.cc_textile_lr_no:
            invoice.cc_textile_lr_no = "LR-CH"
        invoice.action_post()
        return invoice.cc_textile_small_invoice_ids

    def _fresh(self, record):
        record.invalidate_recordset()
        return record

    def _lines(self, account, partner=None):
        domain = [("account_id", "=", account.id), ("parent_state", "=", "posted")]
        if partner:
            domain.append(("partner_id", "=", partner.id))
        return self.env["account.move.line"].search(domain)

    # ------------------------------------------------------------------
    # Posting
    # ------------------------------------------------------------------
    def test_ch_bill_posts_to_ch_sales_without_tax_or_product(self):
        bill = self._ch_bill()
        move = bill.cc_ch_move_id
        self.assertEqual(move.state, "posted")
        self.assertEqual(move.journal_id, self.books.cc_ch_sale_journal_id)
        self.assertTrue(move.cc_textile_is_kachha)
        self.assertEqual(move.date, fields.Date.to_date("2026-05-01"))
        debtor = move.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_receivable_account_id)
        self.assertEqual(debtor.debit, 400.0)
        self.assertEqual(debtor.partner_id, self.partner)
        self.assertEqual(debtor.cc_ch_small_invoice_id, bill)
        self.assertTrue(debtor.no_followup)
        sales = move.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_income_account_id)
        self.assertEqual(sales.credit, 400.0)
        self.assertFalse(move.line_ids.tax_ids)
        self.assertFalse(move.line_ids.product_id)

    def test_bill_is_booked_only_once_the_wt_invoice_is_posted(self):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": 1.0, "price_unit": 1000.0, "tax_ids": [Command.clear()]})],
        })
        order.action_confirm()
        order.cc_textile_small_bill_discount = 30.0
        invoice = order._create_invoices()
        bill = invoice.cc_textile_small_invoice_ids
        self.assertTrue(bill)
        self.assertFalse(bill.cc_ch_move_id)
        if "cc_textile_lr_no" in invoice._fields and not invoice.cc_textile_lr_no:
            invoice.cc_textile_lr_no = "LR-CH"
        invoice.action_post()
        self.assertEqual(bill.cc_ch_move_id.state, "posted")

    def test_single_bill_payment_with_deductions_settles_the_books(self):
        bill = self._ch_bill()
        payment = self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": bill.id,
            "amount": 350.0,
            "method": "cash",
            "date": "2026-06-01",
            "deduction_ids": [
                Command.create({"type_id": self.discount.id, "amount": 30.0}),
                Command.create({"type_id": self.kasar.id, "amount": 20.0}),
            ],
        })
        move = payment.cc_ch_move_id
        self.assertEqual(move.journal_id, self.books.cc_ch_cash_journal_id)
        cash = move.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_cash_account_id)
        self.assertEqual(cash.debit, 350.0)
        discount_account = self.company._cc_ch_deduction_account(self.discount, "customer")
        kasar_account = self.company._cc_ch_deduction_account(self.kasar, "customer")
        self.assertNotEqual(discount_account, kasar_account)
        self.assertEqual(move.line_ids.filtered(lambda l: l.account_id == discount_account).debit, 30.0)
        self.assertEqual(move.line_ids.filtered(lambda l: l.account_id == kasar_account).debit, 20.0)
        self.assertEqual(bill.state, "done")
        self.assertTrue(all(self._lines(self.books.cc_ch_receivable_account_id, self.partner).mapped("reconciled")))

        # Cancelling the payment re-opens the bill in the books too.
        payment.with_context(cc_ch_from_receipt=False)._action_cancel_confirmed()
        self.assertEqual(move.state, "cancel")
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 400.0)

    def test_deduction_only_payment(self):
        bill = self._ch_bill(ch_amount=100.0)
        payment = self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": bill.id,
            "amount": 0.0,
            "method": "other",
            "deduction_ids": [Command.create({"type_id": self.discount.id, "amount": 100.0})],
        })
        cash = payment.cc_ch_move_id.line_ids.filtered(lambda l: l.account_id.account_type == "asset_cash")
        self.assertFalse(cash)
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 0.0)

    # ------------------------------------------------------------------
    # Multi-bill receipt
    # ------------------------------------------------------------------
    def test_one_receipt_settles_several_bills_and_an_opening_due(self):
        opening = self.env["cc.textile.ch.opening"].create({
            "date": "2026-04-01",
            "line_ids": [
                Command.create({"kind": "receivable", "partner_id": self.partner.id, "bill_ref": "OLD-1", "bill_date": "2026-03-10", "amount": 500.0}),
                Command.create({"kind": "cash", "amount": 2000.0}),
            ],
        })
        opening.action_post()
        self.assertEqual(opening.move_id.state, "posted")
        bill_1 = self._ch_bill(ch_amount=400.0, date="2026-05-01")
        bill_2 = self._ch_bill(ch_amount=300.0, date="2026-05-10")
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 1200.0)

        receipt = self.env["cc.textile.ch.receipt"].create({
            "partner_type": "customer",
            "partner_id": self.partner.id,
            "date": "2026-06-15",
            "method": "cash",
            "amount": 1140.0,
            "deduction_ids": [
                Command.create({"type_id": self.vatav.id, "amount": 40.0}),
                Command.create({"type_id": self.kasar.id, "amount": 20.0}),
            ],
        })
        receipt.action_load_bills()
        self.assertEqual(len(receipt.line_ids), 3)
        receipt.action_auto_allocate()
        # Oldest first: the opening due, then the two bills.
        allocation = {line.bill_ref: line.allocated_amount for line in receipt.line_ids}
        self.assertEqual(allocation["OLD-1"], 500.0)
        self.assertEqual(allocation[bill_1.name], 400.0)
        self.assertEqual(allocation[bill_2.name], 300.0)
        receipt.action_post()

        self.assertEqual(receipt.state, "posted")
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 0.0)
        self.assertEqual(bill_1.state, "done")
        self.assertEqual(bill_2.state, "done")
        # Per-bill receipts carry the pro-rata deductions for commissions / statements.
        self.assertEqual(sum(bill_1.payment_ids.mapped("settled_amount")), 400.0)
        self.assertEqual(sum((bill_1 | bill_2).deduction_ids.mapped("amount")) + 0.0 <= 60.0, True)
        self.assertEqual(
            sum(receipt.payment_ids.mapped("amount")) + sum(receipt.payment_ids.mapped("deduction_total")), 700.0
        )
        move = receipt.move_id
        self.assertEqual(move.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_cash_account_id).debit, 1140.0)

        # A receipt-owned bill payment cannot be changed on its own.
        with self.assertRaises(UserError):
            receipt.payment_ids[:1]._action_cancel_confirmed()

        receipt.action_cancel()
        self.assertEqual(move.state, "cancel")
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 1200.0)
        self.assertEqual(bill_1.state, "confirmed")

    def test_receipt_must_be_fully_allocated(self):
        self._ch_bill(ch_amount=400.0)
        receipt = self.env["cc.textile.ch.receipt"].create({
            "partner_type": "customer",
            "partner_id": self.partner.id,
            "amount": 100.0,
        })
        receipt.action_load_bills()
        receipt.line_ids.allocated_amount = 50.0
        with self.assertRaises(UserError):
            receipt.action_post()

    def test_receive_from_selected_bills(self):
        bill_1 = self._ch_bill(ch_amount=400.0)
        bill_2 = self._ch_bill(ch_amount=300.0)
        action = (bill_1 | bill_2).action_cc_ch_receive_payment()
        receipt = self.env["cc.textile.ch.receipt"].browse(action["res_id"])
        self.assertEqual(receipt.amount, 700.0)
        receipt.action_post()
        self.assertEqual((bill_1 | bill_2).mapped("state"), ["done", "done"])

    # ------------------------------------------------------------------
    # Advances
    # ------------------------------------------------------------------
    def _receipt(self, amount, partner=None, partner_type="customer", **vals):
        receipt = self.env["cc.textile.ch.receipt"].create({
            "partner_type": partner_type,
            "partner_id": (partner or self.partner).id,
            "date": "2026-06-15",
            "method": "cash",
            "amount": amount,
            **vals,
        })
        receipt.action_load_bills()
        receipt.action_auto_allocate()
        return receipt

    def _advance_lines(self, partner=None):
        return self._lines(self.books.cc_ch_receivable_account_id, partner or self.partner).filtered("cc_ch_is_advance")

    def test_extra_cash_on_an_opening_is_kept_as_advance(self):
        opening = self.env["cc.textile.ch.opening"].create({
            "date": "2026-04-01",
            "line_ids": [Command.create({"kind": "receivable", "partner_id": self.partner.id, "amount": 100000.0})],
        })
        opening.action_post()
        receipt = self._receipt(102000.0)
        self.assertEqual(receipt.allocated_total, 100000.0)
        self.assertEqual(receipt.difference, 2000.0)
        receipt.action_post()

        self.assertEqual(receipt.state, "posted")
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, -2000.0)
        move = receipt.move_id
        self.assertEqual(move.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_cash_account_id).debit, 102000.0)
        advance = move.line_ids.filtered("cc_ch_is_advance")
        self.assertEqual((advance.credit, advance.amount_residual), (2000.0, -2000.0))
        due = opening.move_id.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_receivable_account_id)
        self.assertTrue(due.reconciled)

    def test_advance_without_any_bill(self):
        receipt = self._receipt(5000.0)
        self.assertFalse(receipt.line_ids)
        receipt.action_post()
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, -5000.0)
        self.assertEqual(self._advance_lines().credit, 5000.0)

    def test_advance_pays_later_bills(self):
        advance_receipt = self._receipt(2000.0)
        advance_receipt.action_post()
        bill = self._ch_bill(ch_amount=2500.0, total=5000.0)

        receipt = self._receipt(500.0)
        advance_line = receipt.line_ids.filtered("is_advance")
        self.assertEqual((advance_line.open_amount, advance_line.allocated_amount), (2000.0, 2000.0))
        self.assertEqual(receipt.line_ids.filtered(lambda l: not l.is_advance).allocated_amount, 2500.0)
        self.assertEqual((receipt.advance_used, receipt.settled_total, receipt.difference), (2000.0, 2500.0, 0.0))
        receipt.action_post()

        self.assertEqual(bill.state, "done")
        self.assertEqual(sum(bill.payment_ids.mapped("settled_amount")), 2500.0)
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 0.0)
        self.assertTrue(advance_receipt.move_id.line_ids.filtered("cc_ch_is_advance").reconciled)
        cash = receipt.move_id.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_cash_account_id)
        self.assertEqual(cash.debit, 500.0)

    def test_part_of_an_advance_and_cancelling(self):
        advance_receipt = self._receipt(2000.0)
        advance_receipt.action_post()
        bill = self._ch_bill(ch_amount=400.0)

        action = bill.action_cc_ch_receive_payment()
        receipt = self.env["cc.textile.ch.receipt"].browse(action["res_id"])
        self.assertEqual(receipt.amount, 0.0)
        self.assertEqual(receipt.advance_used, 400.0)
        receipt.action_post()
        self.assertEqual(bill.state, "done")
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, -1600.0)
        advance = advance_receipt.move_id.line_ids.filtered("cc_ch_is_advance")
        self.assertEqual(advance.amount_residual, -1600.0)

        # The used advance cannot disappear under the receipt that used it.
        with self.assertRaisesRegex(UserError, "already adjusted"):
            advance_receipt.action_cancel()
        receipt.action_cancel()
        self.assertEqual(bill.state, "confirmed")
        self.assertEqual(advance.amount_residual, -2000.0)
        advance_receipt.action_cancel()
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 400.0)

    def test_advance_needs_the_bills_paid_in_full(self):
        self._ch_bill(ch_amount=400.0)
        self._ch_bill(ch_amount=300.0)
        receipt = self._receipt(800.0)
        self.assertEqual(receipt.difference, 100.0)
        receipt.line_ids[1].allocated_amount = 100.0
        with self.assertRaisesRegex(UserError, "Settle the open bills in full"):
            receipt.action_post()

        # Extra money needs no deduction.
        receipt = self._receipt(800.0, deduction_ids=[Command.create({"type_id": self.kasar.id, "amount": 10.0})])
        with self.assertRaisesRegex(UserError, "left over"):
            receipt.action_post()

    def test_allocating_more_than_received_is_refused(self):
        self._ch_bill(ch_amount=400.0)
        receipt = self._receipt(100.0)
        receipt.line_ids.allocated_amount = 400.0
        with self.assertRaisesRegex(UserError, "only 100.00 is settled"):
            receipt.action_post()

    def test_vendor_advance(self):
        vendor_payment = self._receipt(600.0, partner=self.vendor, partner_type="supplier")
        vendor_payment.action_post()
        self.assertEqual(self._fresh(self.vendor).cc_ch_payable, -600.0)
        advance = vendor_payment.move_id.line_ids.filtered("cc_ch_is_advance")
        self.assertEqual((advance.account_id, advance.debit), (self.books.cc_ch_payable_account_id, 600.0))

    # ------------------------------------------------------------------
    # Cash book
    # ------------------------------------------------------------------
    def test_cash_entries(self):
        expense = self.env["cc.textile.ch.cash.entry"].create({"category": "expense", "amount": 150.0, "note": "Tea"})
        expense.action_post()
        withdrawal = self.env["cc.textile.ch.cash.entry"].create({"category": "withdrawal", "amount": 1000.0})
        withdrawal.action_post()
        cash = self.books.cc_ch_cash_account_id
        lines = (expense | withdrawal).move_id.line_ids.filtered(lambda l: l.account_id == cash)
        self.assertEqual(sum(lines.mapped("credit")), 1150.0)
        self.assertEqual(
            expense.move_id.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_cash_expense_account_id).debit,
            150.0,
        )
        self.assertEqual(
            withdrawal.move_id.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_drawings_account_id).debit,
            1000.0,
        )
        expense.action_cancel()
        self.assertEqual(expense.move_id.state, "cancel")

    # ------------------------------------------------------------------
    # Vendor side
    # ------------------------------------------------------------------
    def test_vendor_cash_bill_and_payment(self):
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "cc_textile_full_cash": True,
            "order_line": [Command.create({"product_id": self.product.id, "product_qty": 2.0, "price_unit": 250.0, "tax_ids": [Command.clear()]})],
        })
        order.button_confirm()
        action = order.action_cc_textile_create_cash_bill()
        wizard = self.env[action["res_model"]].with_context(action.get("context", {})).create({"lr_no": "LR-V"})
        wizard.action_confirm()
        bill = order._cc_textile_standalone_small_invoices()
        move = bill.cc_ch_move_id
        self.assertEqual(move.journal_id, self.books.cc_ch_purchase_journal_id)
        creditor = move.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_payable_account_id)
        self.assertEqual(creditor.credit, 500.0)
        self.assertEqual(self._fresh(self.vendor).cc_ch_payable, 500.0)

        receipt = self.env["cc.textile.ch.receipt"].create({
            "partner_type": "supplier",
            "partner_id": self.vendor.id,
            "amount": 480.0,
            "deduction_ids": [Command.create({"type_id": self.kasar.id, "amount": 20.0})],
        })
        receipt.action_auto_allocate()
        receipt.action_post()
        self.vendor.invalidate_recordset()
        self.assertEqual(self._fresh(self.vendor).cc_ch_payable, 0.0)
        self.assertEqual(bill.state, "done")
        kasar = receipt.move_id.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_discount_received_account_id)
        self.assertEqual(kasar.credit, 20.0)

    # ------------------------------------------------------------------
    # Visibility
    # ------------------------------------------------------------------
    def test_salesman_cannot_see_kachha_books(self):
        bill = self._ch_bill()
        as_salesman = self.env(user=self.salesman)
        self.assertFalse(as_salesman["account.move"].search([("id", "=", bill.cc_ch_move_id.id)]))
        self.assertFalse(as_salesman["account.move.line"].search([("move_id", "=", bill.cc_ch_move_id.id)]))
        self.assertFalse(as_salesman["account.journal"].search([("cc_textile_is_kachha", "=", True)]))
        self.assertFalse(as_salesman["account.account"].search([("cc_textile_is_kachha", "=", True)]))
        self.assertFalse(as_salesman["account.journal.group"].search([("cc_textile_is_kachha", "=", True)]))
        # The pakka invoice stays visible.
        self.assertTrue(as_salesman["account.move"].search([("id", "=", bill.account_move_id.id)]))

    def test_total_receivable_and_followup_stay_pakka(self):
        bill = self._ch_bill(ch_amount=400.0, total=1000.0)
        self.partner.invalidate_recordset()
        self.assertEqual(self.partner.credit, 600.0)
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 400.0)
        self.assertEqual(self.partner.cc_ch_total_due, 1000.0)
        self.assertEqual(self.partner.total_due, 600.0)
        self.assertTrue(bill.cc_ch_move_id)

    # ------------------------------------------------------------------
    # Reports
    # ------------------------------------------------------------------
    def _report_lines(self, xmlid, date_to="2026-12-31"):
        report = self.env.ref(xmlid)
        options = report.get_options({
            "date": {"date_from": "2026-01-01", "date_to": date_to, "filter": "custom", "mode": "range"},
            "unfold_all": True,
        })
        return report, options, report._get_lines(options)

    def test_party_ledgers(self):
        self._ch_bill(ch_amount=400.0, total=1000.0)
        _report, _options, lines = self._report_lines("cc_textile_ch_accounting.ch_party_ledger")
        partner_line = next(l for l in lines if l.get("name") == self.partner.display_name)
        balance = next(c["no_format"] for c in partner_line["columns"] if c["expression_label"] == "balance")
        self.assertEqual(balance, 400.0)

        _report, _options, lines = self._report_lines("cc_textile_ch_accounting.ch_party_ledger_combined")
        partner_line = next(l for l in lines if l.get("name") == self.partner.display_name)
        balance = next(c["no_format"] for c in partner_line["columns"] if c["expression_label"] == "balance")
        self.assertEqual(balance, 1000.0)

        # The standard ledger stays pakka.
        _report, _options, lines = self._report_lines("account_reports.partner_ledger_report")
        partner_line = next(l for l in lines if l.get("name") == self.partner.display_name)
        balance = next(c["no_format"] for c in partner_line["columns"] if c["expression_label"] == "balance")
        self.assertEqual(balance, 600.0)

    def test_variants_hidden_without_access(self):
        report = self.env.ref("account_reports.partner_ledger_report")
        ch_variant = self.env.ref("cc_textile_ch_accounting.ch_party_ledger")
        options = report.get_options({})
        self.assertIn(ch_variant.id, [v["id"] for v in options["available_variants"]])
        accountant = new_test_user(
            self.env, login="cc_ch_books_accountant", groups="account.group_account_readonly", name="Pakka Accountant"
        )
        options = report.with_user(accountant).get_options({})
        self.assertNotIn(ch_variant.id, [v["id"] for v in options["available_variants"]])

    def test_pakka_ledger_is_default_and_excludes_kachha(self):
        report = self.env.ref("account_reports.profit_and_loss")
        options = report.get_options({"is_opening_report": True})
        selected = options.get("selected_journal_groups") or {}
        pakka = self.env["account.journal.group"].search([("cc_ch_role", "=", "pakka"), ("company_id", "=", self.company._cc_ch_root().id)])
        self.assertEqual(selected.get("id"), pakka.id)
        self.assertNotIn(self.books.cc_ch_sale_journal_id.id, selected.get("journals", []))

    def test_backfill_is_idempotent(self):
        bill = self._ch_bill()
        move = bill.cc_ch_move_id
        self.env["cc.textile.ch.sync"]._cc_ch_backfill(self.company)
        self.env["cc.textile.ch.sync"]._cc_ch_backfill(self.company)
        self.assertEqual(bill.cc_ch_move_id, move)
        self.assertEqual(self.env["account.move"].search_count([("cc_ch_small_invoice_id", "=", bill.id)]), 1)
        self.assertFalse(bill._cc_ch_check_balances())

    # ------------------------------------------------------------------
    # Calculation safety
    # ------------------------------------------------------------------
    def test_receipt_rounding_keeps_every_total_exact(self):
        bills = self._ch_bill(ch_amount=333.33) | self._ch_bill(ch_amount=333.33) | self._ch_bill(ch_amount=333.34)
        receipt = self.env["cc.textile.ch.receipt"].create({
            "partner_type": "customer",
            "partner_id": self.partner.id,
            "amount": 899.99,
            "deduction_ids": [
                Command.create({"type_id": self.vatav.id, "amount": 66.67}),
                Command.create({"type_id": self.kasar.id, "amount": 33.34}),
            ],
        })
        receipt.action_auto_allocate()
        self.assertEqual(receipt.allocated_total, 1000.0)
        receipt.action_post()
        # Each bill is settled to the paisa and the deduction totals per type are exact.
        self.assertEqual(bills.mapped("remaining_amount"), [0.0, 0.0, 0.0])
        for bill in bills:
            self.assertAlmostEqual(sum(bill.payment_ids.mapped("settled_amount")), bill.total_amount, places=2)
        deductions = receipt.payment_ids.deduction_ids
        self.assertAlmostEqual(sum(deductions.filtered(lambda d: d.type_id == self.vatav).mapped("amount")), 66.67, places=2)
        self.assertAlmostEqual(sum(deductions.filtered(lambda d: d.type_id == self.kasar).mapped("amount")), 33.34, places=2)
        self.assertAlmostEqual(sum(receipt.payment_ids.mapped("amount")), 899.99, places=2)
        move = receipt.move_id
        self.assertAlmostEqual(sum(move.line_ids.mapped("debit")), 1000.0, places=2)
        self.assertAlmostEqual(sum(move.line_ids.mapped("credit")), 1000.0, places=2)
        self.assertEqual(self._fresh(self.partner).cc_ch_receivable, 0.0)

    def test_kachha_books_always_balance(self):
        self._ch_bill(ch_amount=400.0)
        self.env["cc.textile.ch.cash.entry"].create({"category": "expense", "amount": 75.5}).action_post()
        lines = self.env["account.move.line"].search([("cc_textile_is_kachha", "=", True), ("parent_state", "=", "posted")])
        self.assertAlmostEqual(sum(lines.mapped("debit")), sum(lines.mapped("credit")), places=2)

    def test_report_shortcuts_open_on_the_right_ledger(self):
        for xmlid, role in (
            ("cc_textile_ch_accounting.action_ch_pl_combined", "combined"),
            ("cc_textile_ch_accounting.action_ch_pl_kachha", "kachha"),
            ("cc_textile_ch_accounting.action_ch_tb_combined", "combined"),
        ):
            action = self.env.ref(xmlid).run()
            group_id = action["params"]["options"]["__journal_group_action"]["id"]
            report = self.env["account.report"].browse(action["context"]["report_id"])
            options = report.get_options(action["params"]["options"])
            self.assertEqual(self.env["account.journal.group"].browse(group_id).cc_ch_role, role)
            self.assertEqual(options["selected_journal_groups"]["id"], group_id)

    def test_report_shortcuts_survive_a_reload(self):
        """The web client rebuilds the action from the URL on reload or company
        switch; each shortcut must leave a path that leads back to its report."""
        shortcuts = self.env["ir.actions.server"].search([("code", "ilike", "_cc_ch_open_report")])
        self.assertEqual(len(shortcuts), 6)
        actions = [shortcut.run() for shortcut in shortcuts]
        actions.append(self.env["res.partner"].create({"name": "Reload Party"}).action_cc_ch_open_party_ledger())
        for action in actions:
            self.assertTrue(action.get("path"), action["name"])
            stored = self.env["ir.actions.actions"].sudo().search([("path", "=", action["path"])])
            self.assertEqual(len(stored), 1, action["path"])
            reloaded = self.env[stored.type].browse(stored.id)
            if reloaded._name == "ir.actions.server":
                reloaded = reloaded.run()
            else:
                reloaded = reloaded._get_action_dict()
            self.assertEqual(safe_eval(str(reloaded["context"]))["report_id"], action["context"]["report_id"])
