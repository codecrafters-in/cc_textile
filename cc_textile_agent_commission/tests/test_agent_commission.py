from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "cc_textile_agent_commission")
class TestAgentCommission(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.ref("cc_textile_agent_commission.group_agent_commission_enabled").write({
            "user_ids": [Command.link(cls.env.user.id)],
        })
        cls.env.ref("cc_textile_small_bills.group_small_bills_enabled").write({
            "user_ids": [Command.link(cls.env.user.id)],
        })
        cls.env.registry.clear_cache("groups")

        cls.customer_type = cls.env["cc.textile.customer.type"].create({
            "name": "Commission Wholesale",
            "code": "COMM-WH",
        })
        cls.agent_partner = cls.env["res.partner"].create({"name": "Commission Agent"})
        cls.agent = cls.env["cc.textile.agent"].create({
            "partner_id": cls.agent_partner.id,
            "default_commission_percent": 2.0,
        })
        cls.customer = cls.env["res.partner"].create({
            "name": "Commission Customer",
            "cc_textile_customer_type_id": cls.customer_type.id,
            "cc_textile_agent_id": cls.agent.id,
        })
        cls.product = cls.env["product.product"].create({
            "name": "Commission Product",
            "sale_ok": True,
            "type": "service",
            "invoice_policy": "order",
            "lst_price": 300.0,
            "taxes_id": [Command.clear()],
        })

    def _create_order(self, qty=2.0, price=300.0):
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "partner_invoice_id": self.customer.id,
            "partner_shipping_id": self.customer.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": qty,
                "price_unit": price,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        return order

    def _pay_invoice(self, invoice, amount=None, payment_date=None):
        if invoice.state == "draft":
            invoice.action_post()
        values = {}
        if amount is not None:
            values["amount"] = amount
            values["payment_difference_handling"] = "open"
        if payment_date is not None:
            values["payment_date"] = payment_date
        self.env["account.payment.register"].with_context(
            active_model="account.move",
            active_ids=invoice.ids,
        ).create(values).action_create_payments()

    def _create_invoice_with_small_bill(self, order, billed_amount=360.0):
        original_amount = sum(order.order_line.filtered(lambda line: not line.display_type).mapped("price_subtotal"))
        discount = (original_amount - billed_amount) / original_amount * 100.0
        order.write({"cc_textile_small_bill_discount": discount})
        return order._create_invoices()

    def _commission_lines(self, invoice):
        return self.env["cc.textile.agent.commission.line"].search([
            ("account_move_id", "=", invoice.id),
            ("source_type", "=", "invoice"),
        ])

    def _cash_bill_lines(self, small_invoice):
        return self.env["cc.textile.agent.commission.line"].search([
            ("small_invoice_id", "=", small_invoice.id),
            ("source_type", "=", "small_invoice"),
        ])

    def _pay_cash_bill(self, small_invoice, amount, deduction=0.0):
        values = {"small_invoice_id": small_invoice.id, "amount": amount, "method": "cash"}
        if deduction:
            deduction_type = self.env["cc.textile.small.bill.deduction.type"].search([], limit=1)
            values["deduction_ids"] = [Command.create({"type_id": deduction_type.id, "amount": deduction})]
        return self.env["cc.textile.small.invoice.payment"].create(values)

    def _snapshots(self, invoice):
        return self.env["cc.textile.agent.commission.line.payment"].search([
            ("account_move_id", "=", invoice.id),
        ])

    def test_posted_invoice_creates_expected_commission_line(self):
        order = self._create_order()
        invoice = order._create_invoices()
        self.assertFalse(self._commission_lines(invoice))

        invoice.action_post()

        line = self._commission_lines(invoice)
        self.assertEqual(len(line), 1)
        self.assertEqual(line.agent_id, self.agent)
        self.assertEqual(line.partner_id, self.customer)
        self.assertEqual(line.base_amount, 600.0)
        self.assertEqual(line.base_amount_taxed, 600.0)
        self.assertEqual(line.commission_percent, 2.0)
        self.assertEqual(line.commission_amount, 12.0)
        self.assertEqual(line.commission_payable, 0.0)
        self.assertEqual(line.amount_payable_remaining, 0.0)
        self.assertEqual(line.payout_status, "none")
        self.assertFalse(line.payment_completed)
        self.assertFalse(line.allocation_ids)

        self._pay_invoice(invoice)

        self.assertEqual(line.commission_payable, 12.0)
        self.assertEqual(line.amount_payable_remaining, 12.0)
        self.assertTrue(line.payment_completed)
        self.assertTrue(line.last_payment_date)

    def test_manual_invoice_line_without_product_earns_commission(self):
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.customer.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [Command.create({
                "name": "Gross total typed in by hand",
                "quantity": 166.0,
                "price_unit": 289.94,
                "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()

        line = self._commission_lines(invoice)
        self.assertEqual(len(line), 1)
        self.assertFalse(line.product_id)
        self.assertEqual(line.agent_id, self.agent)
        self.assertEqual(line.commission_percent, 2.0)
        self.assertAlmostEqual(line.base_amount, 48130.04, places=2)
        self.assertAlmostEqual(line.commission_amount, 962.6, places=2)

        # Still there after a payment re-syncs the invoice.
        self._pay_invoice(invoice)
        self.assertEqual(self._commission_lines(invoice), line)
        self.assertAlmostEqual(line.commission_payable, 962.6, places=2)

    def test_taxed_base_amount_includes_taxes(self):
        tax = self.env["account.tax"].create({
            "name": "Commission GST 5%",
            "amount": 5.0,
            "type_tax_use": "sale",
        })
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 2.0,
                "price_unit": 300.0,
                "tax_ids": [Command.set(tax.ids)],
            })],
        })
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()

        line = self._commission_lines(invoice)
        self.assertEqual(line.base_amount, 600.0)
        self.assertEqual(line.base_amount_taxed, 630.0)
        # Commission stays on the untaxed base.
        self.assertEqual(line.commission_amount, 12.0)

    # ------------------------------------------------------------------
    # Deductions: only money actually received earns commission
    # ------------------------------------------------------------------
    def _book_kasar(self, invoice, amount, label="Discount / Kasar"):
        """Reproduce what cc_textile_payment_discount books: a misc entry
        Dr discount / Cr receivable, reconciled against the invoice."""
        receivable_lines = invoice.line_ids.filtered(
            lambda move_line: move_line.account_id.account_type == "asset_receivable"
            and not move_line.reconciled
        )
        receivable_account = receivable_lines[0].account_id
        company = invoice.company_id
        discount_account = self.env["account.account"].search([
            ("company_ids", "in", company.id),
            ("account_type", "=", "expense"),
        ], limit=1)
        journal = self.env["account.journal"].search([
            ("type", "=", "general"),
            ("company_id", "=", (company.root_id or company).id),
        ], limit=1)
        entry = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": journal.id,
            "date": invoice.invoice_date or fields.Date.context_today(self.env.user),
            "ref": "%s - %s" % (label, invoice.name),
            "company_id": company.id,
            "line_ids": [
                Command.create({
                    "name": label,
                    "account_id": discount_account.id,
                    "partner_id": invoice.commercial_partner_id.id,
                    "debit": amount,
                    "credit": 0.0,
                }),
                Command.create({
                    "name": label,
                    "account_id": receivable_account.id,
                    "partner_id": invoice.commercial_partner_id.id,
                    "debit": 0.0,
                    "credit": amount,
                }),
            ],
        })
        entry.action_post()
        (
            receivable_lines
            + entry.line_ids.filtered(lambda row: row.account_id == receivable_account)
        ).reconcile()
        return entry

    def test_kasar_is_excluded_from_commission_base(self):
        # 600 billed, 100 waived as kasar, 500 collected -> commission on 500 only.
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)

        self._book_kasar(invoice, 100.0)
        self.assertEqual(invoice.amount_residual, 500.0)
        # The kasar alone brings no money in, so nothing is payable yet.
        self.assertEqual(line.invoice_paid_ratio, 0.0)
        self.assertEqual(line.commission_payable, 0.0)

        self._pay_invoice(invoice)

        # "in_payment" when the bank journal uses an outstanding account.
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertAlmostEqual(line.invoice_paid_ratio, 500.0 / 600.0)
        self.assertEqual(line.base_amount_received, 500.0)
        self.assertEqual(line.commission_payable, 10.0)  # 2% of 500, not of 600
        self.assertEqual(line.commission_amount, 10.0)
        self.assertEqual(line.discount_amount, 100.0)
        self.assertAlmostEqual(line.discount_percent, 100.0 / 6.0, places=2)
        self.assertTrue(line.payment_completed)

    def test_kasar_on_taxed_invoice_never_eats_into_the_tax(self):
        # 1000 goods + 50 tax = 1050 billed, 100 kasar, 950 collected.
        # Commission base = 1000 - 100 = 900; the 50 tax never earns commission.
        tax = self.env["account.tax"].create({
            "name": "Commission GST 5% Kasar",
            "amount": 5.0,
            "type_tax_use": "sale",
        })
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 2.0,
                "price_unit": 500.0,
                "tax_ids": [Command.set(tax.ids)],
            })],
        })
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertEqual(invoice.amount_untaxed, 1000.0)
        self.assertEqual(invoice.amount_total, 1050.0)

        self._book_kasar(invoice, 100.0)
        self._pay_invoice(invoice)

        line = self._commission_lines(invoice)
        # "in_payment" when the bank journal uses an outstanding account.
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertEqual(line.base_amount, 1000.0)
        self.assertEqual(line.base_amount_taxed, 1050.0)
        self.assertAlmostEqual(line.invoice_paid_ratio, 0.9)
        self.assertEqual(line.base_amount_received, 900.0)
        self.assertEqual(line.commission_payable, 18.0)  # 2% of 900
        self.assertEqual(line.discount_amount, 100.0)
        self.assertAlmostEqual(line.discount_percent, 10.0)

    def test_credit_note_discount_takes_only_its_untaxed_part(self):
        # 10,000 + 5% tax = 10,500. A 5% discount is given as a credit note
        # (500 + 25 tax = 525) and 9,975 is received. Commission base = 9,500.
        tax = self.env["account.tax"].create({
            "name": "Commission GST 5% Credit Note",
            "amount": 5.0,
            "type_tax_use": "sale",
        })
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1.0,
                "price_unit": 10000.0,
                "tax_ids": [Command.set(tax.ids)],
            })],
        })
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertEqual(invoice.amount_total, 10500.0)
        line = self._commission_lines(invoice)

        refund = self.env["account.move"].create({
            "move_type": "out_refund",
            "partner_id": self.customer.id,
            "invoice_date": invoice.invoice_date,
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "name": "5% discount",
                "quantity": 1.0,
                "price_unit": 500.0,
                "tax_ids": [Command.set(tax.ids)],
            })],
        })
        refund.action_post()
        self.assertEqual(refund.amount_total, 525.0)
        (invoice.line_ids | refund.line_ids).filtered(
            lambda row: row.account_id.account_type == "asset_receivable"
        ).reconcile()
        self.assertFalse(line.payment_completed)
        self.assertEqual(line.commission_payable, 0.0)

        self._pay_invoice(invoice)
        # "in_payment" when the bank journal uses an outstanding account.
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertTrue(line.payment_completed)
        self.assertEqual(line.base_amount_taxed, 10500.0)
        self.assertEqual(line.amount_received, 9975.0)
        self.assertEqual(line.discount_amount, 500.0)
        self.assertAlmostEqual(line.discount_percent, 5.0)
        self.assertEqual(line.base_amount_received, 9500.0)
        self.assertEqual(line.commission_amount, 190.0)  # 2% of 9,500
        self.assertEqual(line.commission_payable, 190.0)

    def test_kasar_with_partial_cash_earns_nothing_yet(self):
        # 600 billed, 100 kasar, only 250 of the remaining 500 collected.
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)

        self._book_kasar(invoice, 100.0)
        self._pay_invoice(invoice, amount=250.0)

        self.assertAlmostEqual(line.invoice_paid_ratio, 500.0 / 600.0 * 0.5)
        self.assertEqual(line.base_amount_received, 250.0)
        self.assertEqual(line.discount_amount, 100.0)
        self.assertEqual(line.commission_payable, 0.0)
        self.assertEqual(line.commission_amount, 12.0, "still the expected commission until settled")
        self.assertFalse(line.payment_completed)

    def test_commission_only_on_settled_bill(self):
        # 10,000 billed. 9,000 received: not settled, no commission.
        # The last 1,000 is given as kasar: settled, 10% discount, commission on 9,000.
        order = self._create_order(qty=1.0, price=10000.0)
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)

        self._pay_invoice(invoice, amount=9000.0)
        self.assertFalse(line.payment_completed)
        self.assertEqual(line.base_amount_received, 9000.0)
        self.assertEqual(line.discount_amount, 0.0)
        self.assertEqual(line.commission_payable, 0.0)
        self.assertEqual(line.amount_payable_remaining, 0.0)
        payout = self.env["cc.textile.agent.commission.payout"].create({"agent_id": self.agent.id})
        self.assertFalse(payout.allocation_ids, "an unsettled bill cannot be paid out")

        self._book_kasar(invoice, 1000.0)
        # "in_payment" when the bank journal uses an outstanding account.
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertTrue(line.payment_completed)
        self.assertEqual(line.discount_amount, 1000.0)
        self.assertAlmostEqual(line.discount_percent, 10.0)
        self.assertEqual(line.base_amount_received, 9000.0)
        self.assertEqual(line.amount_received, 9000.0)
        self.assertEqual(line.commission_amount, 180.0)  # 2% of 9,000
        self.assertEqual(line.commission_payable, 180.0)
        payout.action_load_available_lines()
        self.assertEqual(payout.total_amount, 180.0)

    def test_payment_write_off_is_excluded_from_commission_base(self):
        # "Mark as fully paid": 480 cash, 120 written off inside the payment entry.
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)

        write_off_account = self.env["account.account"].search([
            ("company_ids", "in", invoice.company_id.id),
            ("account_type", "=", "expense"),
        ], limit=1)
        self.env["account.payment.register"].with_context(
            active_model="account.move",
            active_ids=invoice.ids,
        ).create({
            "amount": 480.0,
            "payment_difference_handling": "reconcile",
            "writeoff_account_id": write_off_account.id,
            "writeoff_label": "Write-off",
        }).action_create_payments()

        # "in_payment" when the bank journal uses an outstanding account.
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))
        self.assertAlmostEqual(line.invoice_paid_ratio, 0.8)
        self.assertEqual(line.base_amount_received, 480.0)
        self.assertEqual(line.commission_payable, 9.6)  # 2% of 480, not of 600
        snapshot = self._snapshots(invoice)
        self.assertEqual(snapshot.amount_matched, 480.0)
        self.assertEqual(snapshot.amount_deduction, 120.0)

    def test_cash_bill_deduction_is_its_own_discount(self):
        # WT invoice 360 + CH cash bill 240; the cash bill is settled with 200
        # cash and 40 deducted. The invoice line is untouched by the deduction.
        order = self._create_order()
        invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        invoice.action_post()
        small_invoice = invoice.cc_textile_small_invoice_ids
        invoice_line = self._commission_lines(invoice)
        cash_line = self._cash_bill_lines(small_invoice)

        self._pay_invoice(invoice)
        self._pay_cash_bill(small_invoice, 200.0, deduction=40.0)

        self.assertEqual(small_invoice.payment_state, "paid")
        self.assertEqual(invoice_line.base_amount, 360.0)
        self.assertEqual(invoice_line.discount_amount, 0.0)
        self.assertEqual(invoice_line.commission_payable, 7.2)  # 2% of 360
        self.assertEqual(cash_line.base_amount, 240.0)
        self.assertEqual(cash_line.base_amount_received, 200.0)
        self.assertEqual(cash_line.amount_received, 200.0)
        self.assertEqual(cash_line.discount_amount, 40.0)
        self.assertAlmostEqual(cash_line.discount_percent, 40.0 / 2.4, places=2)
        self.assertEqual(cash_line.commission_payable, 4.0)  # 2% of 200

    def test_partial_payment_waits_for_settlement_and_snapshots(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)

        self._pay_invoice(invoice, amount=240.0)

        self.assertEqual(line.invoice_paid_ratio, 0.4)
        self.assertEqual(line.base_amount_received, 240.0)
        self.assertEqual(line.commission_payable, 0.0)
        self.assertEqual(line.amount_payable_remaining, 0.0)
        self.assertFalse(line.payment_completed)
        snapshots = self._snapshots(invoice)
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(snapshots.amount_matched, 240.0)
        self.assertEqual(snapshots.payment_source, "invoice")
        self.assertFalse(snapshots.is_refund)

        self._pay_invoice(invoice, amount=360.0)

        self.assertEqual(line.commission_payable, 12.0)
        self.assertTrue(line.payment_completed)
        self.assertEqual(len(self._snapshots(invoice)), 2)
        self.assertEqual(line.last_payment_date, max(self._snapshots(invoice).mapped("date")))

    def test_late_payment_days_are_tracked(self):
        order = self._create_order()
        invoice = order._create_invoices()
        due_date = fields.Date.context_today(self.env.user) - timedelta(days=10)
        invoice.invoice_date_due = due_date
        invoice.action_post()
        line = self._commission_lines(invoice)

        self.assertEqual(line.invoice_date_due, due_date)
        self.assertEqual(line.days_overdue, 10)
        overdue_lines = self.env["cc.textile.agent.commission.line"].search([
            ("days_overdue", ">", 5),
            ("account_move_id", "=", invoice.id),
        ])
        self.assertEqual(overdue_lines, line)

        self._pay_invoice(invoice)

        snapshot = self._snapshots(invoice)
        self.assertEqual(snapshot.days_late, 10)
        self.assertTrue(line.payment_completed)
        self.assertEqual(line.days_overdue, (line.last_payment_date - due_date).days)

    def test_invoice_and_cash_bill_are_separate_lines(self):
        order = self._create_order()
        invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids
        self.assertFalse(self._cash_bill_lines(small_invoice), "nothing before the invoice is posted")
        invoice.action_post()

        invoice_line = self._commission_lines(invoice)
        cash_line = self._cash_bill_lines(small_invoice)
        self.assertEqual(len(invoice_line), 1)
        self.assertEqual(len(cash_line), 1)
        self.assertEqual(invoice_line.base_amount, 360.0)
        self.assertEqual(invoice_line.base_amount_small, 0.0)
        self.assertEqual(invoice_line.commission_amount, 7.2)
        self.assertEqual(cash_line.source_type, "small_invoice")
        self.assertEqual(cash_line.account_move_id, invoice, "the cash bill line still shows its invoice")
        self.assertEqual(cash_line.agent_id, self.agent)
        self.assertEqual(cash_line.partner_id, self.customer)
        self.assertEqual(cash_line.sale_order_id, order)
        self.assertEqual(cash_line.base_amount, 240.0)
        self.assertEqual(cash_line.commission_amount, 4.8)
        self.assertEqual(invoice.cc_textile_commission_expected, 12.0)
        self.assertEqual(invoice.cc_textile_commission_line_count, 2)

        # Invoice settled: its commission is payable; the open cash bill earns nothing yet.
        self._pay_invoice(invoice)
        self.assertTrue(invoice_line.payment_completed)
        self.assertEqual(invoice_line.commission_payable, 7.2)
        self.assertFalse(cash_line.payment_completed)
        self.assertEqual(cash_line.commission_payable, 0.0)
        self.assertEqual(invoice_line.payment_snapshot_ids.payment_source, "invoice")
        payout = self.env["cc.textile.agent.commission.payout"].create({"agent_id": self.agent.id})
        self.assertEqual(payout.allocation_ids.commission_line_id, invoice_line)
        self.assertEqual(payout.total_amount, 7.2)
        payout.action_confirm()

        # Half the cash bill: still not settled.
        self._pay_cash_bill(small_invoice, small_invoice.total_amount / 2.0)
        self.assertEqual(cash_line.base_amount_received, 120.0)
        self.assertEqual(cash_line.commission_payable, 0.0)

        # Cash bill settled: its own commission becomes payable in a new payout.
        self._pay_cash_bill(small_invoice, small_invoice.total_amount - small_invoice.paid_amount)
        self.assertTrue(cash_line.payment_completed)
        self.assertEqual(cash_line.commission_payable, 4.8)
        self.assertTrue(cash_line.last_payment_date)
        self.assertEqual(len(cash_line.payment_snapshot_ids), 2)
        self.assertEqual(set(cash_line.payment_snapshot_ids.mapped("payment_source")), {"small_invoice"})
        self.assertEqual(invoice_line.commission_payable, 7.2)
        second = self.env["cc.textile.agent.commission.payout"].create({"agent_id": self.agent.id})
        self.assertEqual(second.allocation_ids.commission_line_id, cash_line)
        self.assertEqual(second.total_amount, 4.8)

    def test_cash_bill_settled_before_invoice(self):
        order = self._create_order()
        invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        invoice.action_post()
        small_invoice = invoice.cc_textile_small_invoice_ids

        self._pay_cash_bill(small_invoice, small_invoice.total_amount)
        self.assertEqual(self._cash_bill_lines(small_invoice).commission_payable, 4.8)
        self.assertEqual(self._commission_lines(invoice).commission_payable, 0.0)

        self._pay_invoice(invoice)
        self.assertEqual(self._commission_lines(invoice).commission_payable, 7.2)

    def test_invoice_reset_to_draft_drops_cash_bill_lines(self):
        order = self._create_order()
        invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        invoice.action_post()
        small_invoice = invoice.cc_textile_small_invoice_ids
        self.assertTrue(self._cash_bill_lines(small_invoice))

        invoice.button_draft()
        self.assertFalse(self._commission_lines(invoice))
        self.assertFalse(self._cash_bill_lines(small_invoice))

    def test_payout_batches_lines_without_accounting_move(self):
        order = self._create_order()
        invoice = order._create_invoices()
        self._pay_invoice(invoice)
        line = self._commission_lines(invoice)
        # Pakka entries only: with CH Books installed the payout is booked in the
        # hidden kachha journals, which is the point of that module.
        pakka = [("cc_textile_is_kachha", "=", False)] if "cc_textile_is_kachha" in self.env["account.move"]._fields else []
        move_count = self.env["account.move"].search_count(pakka)
        self.assertEqual(line.amount_paid, 0.0)
        self.assertEqual(line.amount_pending, 12.0)
        self.assertEqual(line.amount_payable_remaining, 12.0)
        self.assertEqual(line.amount_in_payout, 0.0)

        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        allocation = payout.allocation_ids
        self.assertEqual(allocation.commission_line_id, line)
        self.assertEqual(allocation.amount, 12.0)
        self.assertEqual(payout.total_amount, 12.0)
        self.assertEqual(line.amount_payable_remaining, 0.0)
        self.assertEqual(line.amount_in_payout, 12.0)
        self.assertEqual(line.payout_status, "allocated")

        payout.action_confirm()
        payment = self.env["cc.textile.agent.commission.payout.payment"].create({
            "payout_id": payout.id,
            "amount": 6.0,
            "method": "cash",
        })
        self.assertEqual(payment.state, "active")
        self.assertEqual(payout.state, "partial")
        self.assertEqual(payout.paid_amount, 6.0)
        self.assertEqual(payout.balance_amount, 6.0)
        self.assertEqual(line.amount_paid, 0.0)
        self.assertEqual(line.amount_in_payout, 12.0)

        self.env["cc.textile.agent.commission.payout.payment"].create({
            "payout_id": payout.id,
            "amount": 6.0,
            "method": "upi",
        })
        self.assertEqual(payout.state, "paid")
        self.assertEqual(line.amount_paid, 12.0)
        self.assertEqual(line.amount_pending, 0.0)
        self.assertEqual(line.amount_in_payout, 0.0)
        self.assertEqual(line.payout_status, "paid")
        self.assertEqual(self.env["account.move"].search_count(pakka), move_count)

    def test_partial_commission_paid_over_multiple_payouts(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)

        self._pay_invoice(invoice)
        self.assertEqual(line.commission_payable, 12.0)

        payout_a = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        payout_a.allocation_ids.amount = 6.0
        self.assertEqual(payout_a.total_amount, 6.0)
        self.assertEqual(line.amount_payable_remaining, 6.0)
        self.assertEqual(line.payout_status, "partial")
        payout_a.action_confirm()
        payout_a._register_payment({"amount": 6.0, "method": "cash"})
        self.assertEqual(payout_a.state, "paid")
        self.assertEqual(line.amount_paid, 6.0)
        self.assertEqual(line.amount_payable_remaining, 6.0)

        payout_b = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        self.assertEqual(payout_b.total_amount, 6.0)
        payout_b.action_confirm()
        payout_b._register_payment({"amount": 6.0, "method": "upi"})

        self.assertEqual(line.amount_paid, 12.0)
        self.assertEqual(line.amount_payable_remaining, 0.0)
        self.assertEqual(line.payout_status, "paid")
        self.assertEqual(len(line.allocation_ids), 2)

    def test_unreconcile_shows_negative_remaining_without_blocking(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)

        self._pay_invoice(invoice)
        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        payout.action_confirm()
        self.assertEqual(line.amount_allocated, 12.0)

        receivable_lines = invoice.line_ids.filtered(
            lambda move_line: move_line.account_id.account_type == "asset_receivable"
        )
        receivable_lines.remove_move_reconcile()

        self.assertEqual(line.invoice_paid_ratio, 0.0)
        self.assertFalse(line.payment_completed)
        self.assertEqual(line.commission_payable, 0.0)
        self.assertEqual(line.amount_payable_remaining, -12.0)
        self.assertFalse(self._snapshots(invoice))
        self.assertEqual(self.agent.amount_to_pay, -12.0)
        # Nothing is blocked: the payout keeps its allocation and can be paid.
        payout._register_payment({"amount": 12.0, "method": "cash"})
        self.assertEqual(payout.state, "paid")

    def test_confirm_blocks_allocation_above_payable(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)
        self._pay_invoice(invoice)

        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        self.assertEqual(payout.allocation_ids.amount, 12.0)
        # The customer payment is removed before the payout is confirmed: the bill
        # is no longer settled, so nothing is payable and confirming is blocked.
        receivable_lines = invoice.line_ids.filtered(
            lambda move_line: move_line.account_id.account_type == "asset_receivable"
        )
        receivable_lines.remove_move_reconcile()
        self.assertEqual(line.commission_payable, 0.0)
        with self.assertRaises(UserError):
            payout.action_confirm()

        self._pay_invoice(invoice)
        self.assertEqual(line.commission_payable, 12.0)
        payout.action_confirm()
        self.assertEqual(payout.state, "confirmed")

    def test_reset_to_draft_removes_unallocated_lines(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertTrue(self._commission_lines(invoice))

        invoice.button_draft()

        self.assertFalse(self._commission_lines(invoice))
        self.assertFalse(self._snapshots(invoice))

    def test_reset_to_draft_keeps_allocated_lines_with_zero_ratio(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)
        self._pay_invoice(invoice)
        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        payout.action_confirm()

        receivable_lines = invoice.line_ids.filtered(
            lambda move_line: move_line.account_id.account_type == "asset_receivable"
        )
        receivable_lines.remove_move_reconcile()
        invoice.button_draft()

        self.assertTrue(line.exists())
        self.assertEqual(line.invoice_paid_ratio, 0.0)
        self.assertEqual(line.commission_payable, 0.0)
        self.assertEqual(line.amount_allocated, 12.0)

    def test_full_refund_zeroes_payable(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()
        line = self._commission_lines(invoice)

        invoice._reverse_moves(default_values_list=[{}], cancel=True)

        self.assertEqual(invoice.payment_state, "reversed")
        self.assertEqual(line.invoice_paid_ratio, 0.0)
        self.assertEqual(line.commission_payable, 0.0)
        refund_snapshots = self._snapshots(invoice)
        self.assertTrue(refund_snapshots)
        self.assertTrue(all(refund_snapshots.mapped("is_refund")))

    def test_invoice_form_shows_expected_and_payable(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.action_post()

        self.assertEqual(invoice.cc_textile_commission_expected, 12.0)
        self.assertEqual(invoice.cc_textile_commission_payable, 0.0)
        self.assertEqual(invoice.cc_textile_commission_line_count, 1)

        self._pay_invoice(invoice, amount=240.0)
        self.assertEqual(invoice.cc_textile_commission_payable, 0.0)
        self._pay_invoice(invoice)
        self.assertEqual(invoice.cc_textile_commission_payable, 12.0)

        action = invoice.action_view_cc_textile_commission_lines()
        self.assertEqual(action["domain"], [("account_move_id", "=", invoice.id)])

    def test_no_agent_or_zero_amount_creates_nothing(self):
        plain_customer = self.env["res.partner"].create({"name": "No Agent Customer"})
        order = self.env["sale.order"].create({
            "partner_id": plain_customer.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1.0,
                "price_unit": 100.0,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertFalse(self._commission_lines(invoice))

        zero_order = self._create_order(qty=1.0, price=0.0)
        zero_invoice = zero_order._create_invoices()
        zero_invoice.action_post()
        self.assertFalse(self._commission_lines(zero_invoice))

    def test_rounding_never_blocks_full_payout(self):
        self.agent.default_commission_percent = 2.5
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [
                Command.create({
                    "product_id": self.product.id,
                    "product_uom_qty": 1.0,
                    "price_unit": price,
                    "tax_ids": [Command.clear()],
                })
                for price in (33.33, 66.67, 99.99)
            ],
        })
        order.action_confirm()
        invoice = order._create_invoices()
        self._pay_invoice(invoice)

        lines = self._commission_lines(invoice)
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertEqual(line.commission_payable, line.commission_amount)

        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        payout.action_confirm()
        self.assertEqual(payout.total_amount, sum(lines.mapped("commission_amount")))

    def test_payout_removed_draft_allocation_is_available_again(self):
        order = self._create_order()
        invoice = order._create_invoices()
        self._pay_invoice(invoice)
        line = self._commission_lines(invoice)

        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        payout.allocation_ids.unlink()

        self.assertEqual(line.amount_payable_remaining, 12.0)
        second_payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        self.assertEqual(second_payout.allocation_ids.commission_line_id, line)

    def test_cancelled_payout_releases_payable_and_keeps_audit_rows(self):
        order = self._create_order()
        invoice = order._create_invoices()
        self._pay_invoice(invoice)
        line = self._commission_lines(invoice)

        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        payout.action_confirm()
        payout.action_cancel()

        self.assertEqual(payout.state, "cancelled")
        self.assertEqual(len(line.allocation_ids), 1)
        self.assertEqual(line.amount_allocated, 0.0)
        self.assertEqual(line.amount_payable_remaining, 12.0)
        self.assertEqual(line.payout_status, "none")

    def test_order_agent_prefilled_from_partner_and_saved_back(self):
        from odoo.tests import Form

        order_form = Form(self.env["sale.order"])
        order_form.partner_id = self.customer
        self.assertEqual(order_form.cc_textile_agent_id, self.agent)
        with order_form.order_line.new() as line:
            line.product_id = self.product
            line.product_uom_qty = 1.0
        order = order_form.save()

        # Changing the agent on the order updates the customer on confirm.
        other_agent_partner = self.env["res.partner"].create({"name": "Other Agent"})
        other_agent = self.env["cc.textile.agent"].create({
            "partner_id": other_agent_partner.id,
        })
        order.cc_textile_agent_id = other_agent
        order.action_confirm()
        self.assertEqual(
            self.customer.commercial_partner_id.cc_textile_agent_id, other_agent
        )

    # ------------------------------------------------------------------
    # Full cash (CH) orders — commission from standalone cash bills
    # ------------------------------------------------------------------
    def _create_full_cash_order(self, qty=2.0, price=300.0):
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "partner_invoice_id": self.customer.id,
            "partner_shipping_id": self.customer.id,
            "cc_textile_full_cash": True,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": qty,
                "price_unit": price,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        return order

    def _create_cash_bill(self, order):
        action = order.action_cc_textile_create_cash_bill()
        wizard = self.env[action["res_model"]].with_context(action.get("context", {})).create({})
        wizard.action_confirm()
        return order.cc_textile_small_invoice_ids.filtered(
            lambda invoice: not invoice.account_move_id and invoice.state != "cancelled"
        )

    def _standalone_commission_lines(self, cash_invoice):
        return self.env["cc.textile.agent.commission.line"].search([
            ("small_invoice_id", "=", cash_invoice.id),
            ("account_move_id", "=", False),
        ])

    def test_full_cash_bill_creates_commission_line(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)

        lines = self._standalone_commission_lines(cash_invoice)
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines.source_type, "small_invoice")
        self.assertFalse(lines.account_move_id)
        self.assertEqual(lines.agent_id, self.agent)
        self.assertEqual(lines.partner_id, self.customer)
        self.assertEqual(lines.sale_order_id, order)
        self.assertEqual(lines.base_amount, 600.0)
        self.assertEqual(lines.base_amount_small, 600.0)
        self.assertEqual(lines.base_amount_invoice, 0.0)
        self.assertEqual(lines.commission_amount, 12.0)  # 2% of 600
        # Nothing received yet -> nothing payable.
        self.assertEqual(lines.commission_payable, 0.0)
        self.assertFalse(lines.payment_completed)

    def test_full_cash_commission_payable_follows_cash_payments(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)
        line = self._standalone_commission_lines(cash_invoice)

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 300.0,
            "method": "cash",
        })
        self.assertEqual(line.small_paid_ratio, 0.5)
        self.assertEqual(line.commission_payable, 0.0, "half paid: not settled yet")
        self.assertFalse(line.payment_completed)
        self.assertEqual(len(line.payment_snapshot_ids), 1)

        # Settle the rest with cash + a deduction: the bill flips to paid, but the
        # 50 deducted was never received, so only 550 of the 600 earns commission.
        deduction_type = self.env["cc.textile.small.bill.deduction.type"].search([], limit=1)
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 250.0,
            "method": "upi",
            "deduction_ids": [
                Command.create({"type_id": deduction_type.id, "amount": 50.0}),
            ],
        })
        self.assertEqual(cash_invoice.payment_state, "paid")
        self.assertAlmostEqual(line.small_paid_ratio, 550.0 / 600.0)
        self.assertEqual(line.base_amount_received, 550.0)
        self.assertEqual(line.commission_payable, 11.0)
        self.assertEqual(line.commission_amount, 11.0)
        self.assertEqual(line.discount_amount, 50.0)
        self.assertAlmostEqual(line.discount_percent, 50.0 / 6.0, places=2)
        self.assertTrue(line.payment_completed)
        self.assertTrue(line.last_payment_date)
        self.assertEqual(len(line.payment_snapshot_ids), 2)
        deduction_snapshot = line.payment_snapshot_ids.filtered(
            lambda row: row.amount_deduction
        )
        self.assertEqual(deduction_snapshot.amount_deduction, 50.0)
        self.assertEqual(deduction_snapshot.amount_matched, 250.0)
        self.assertFalse(deduction_snapshot.is_deduction)

    def test_full_cash_deduction_only_payment_earns_no_commission(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)
        line = self._standalone_commission_lines(cash_invoice)
        deduction_type = self.env["cc.textile.small.bill.deduction.type"].search([], limit=1)

        # The whole bill is waived: settled, but nothing was ever collected.
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 0.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": deduction_type.id, "amount": 600.0}),
            ],
        })

        self.assertEqual(cash_invoice.payment_state, "paid")
        self.assertEqual(line.small_paid_ratio, 0.0)
        self.assertEqual(line.base_amount_received, 0.0)
        self.assertEqual(line.commission_payable, 0.0)
        self.assertTrue(line.payment_snapshot_ids.is_deduction)
        self.assertFalse(line.last_payment_date)

    def test_full_cash_cancelled_bill_drops_commission(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)
        self.assertTrue(self._standalone_commission_lines(cash_invoice))

        bill = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
        bill._action_cancel_confirmed()
        self.assertEqual(cash_invoice.state, "cancelled")
        self.assertFalse(self._standalone_commission_lines(cash_invoice))

    def test_full_cash_commission_without_agent_is_skipped(self):
        customer = self.env["res.partner"].create({"name": "Cash Customer No Agent"})
        order = self.env["sale.order"].create({
            "partner_id": customer.id,
            "cc_textile_full_cash": True,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1.0,
                "price_unit": 300.0,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        cash_invoice = self._create_cash_bill(order)
        self.assertTrue(cash_invoice)
        self.assertFalse(self._standalone_commission_lines(cash_invoice))

    def test_full_cash_refresh_rebuilds_commission_lines(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)
        lines = self._standalone_commission_lines(cash_invoice)
        lines.unlink()
        self.env["cc.textile.agent.commission.line"].action_refresh_commission_lines()
        rebuilt = self._standalone_commission_lines(cash_invoice)
        self.assertEqual(len(rebuilt), 1)
        self.assertEqual(rebuilt.base_amount, 600.0)

    def test_refresh_with_one_company_selected(self):
        """Refreshing from a branch with only that branch selected must not read
        the parent's invoices (record rules), and must still rebuild the branch."""
        root = self.env.company
        branch = self.env["res.company"].create({"name": "Commission Branch", "parent_id": root.id})
        self.customer.with_company(branch).property_account_receivable_id = (
            self.customer.with_company(root).property_account_receivable_id
        )
        root_invoice = self._create_order()._create_invoices()
        root_invoice.action_post()
        branch_invoice = self.env["account.move"].with_company(branch).create({
            "move_type": "out_invoice",
            "company_id": branch.id,
            "partner_id": self.customer.id,
            "invoice_date": fields.Date.today(),
            "invoice_line_ids": [Command.create({
                "name": "Branch sale", "quantity": 1.0, "price_unit": 1000.0, "tax_ids": [Command.clear()],
            })],
        })
        branch_invoice.action_post()
        self._commission_lines(branch_invoice).unlink()
        root_line = self._commission_lines(root_invoice)

        user = new_test_user(
            self.env,
            login="cc_commission_refresh_user",
            groups="sales_team.group_sale_manager,account.group_account_invoice,"
            "cc_textile_agent_commission.group_agent_commission_enabled",
            company_id=branch.id,
            company_ids=[Command.set((root | branch).ids)],
        )
        self.env["cc.textile.agent.commission.line"].with_user(user).with_context(
            allowed_company_ids=branch.ids
        ).action_refresh_commission_lines()

        self.assertAlmostEqual(self._commission_lines(branch_invoice).commission_amount, 20.0, places=2)
        self.assertEqual(self._commission_lines(root_invoice), root_line)

    def test_full_cash_commission_only_on_settled_bill(self):
        # Cash bill 10,000: 9,000 received is not settled; the last 1,000 deducted
        # settles it with a 10% discount and commission on 9,000.
        order = self._create_full_cash_order(qty=1.0, price=10000.0)
        cash_invoice = self._create_cash_bill(order)
        line = self._standalone_commission_lines(cash_invoice)

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 9000.0,
            "method": "cash",
        })
        self.assertFalse(line.payment_completed)
        self.assertEqual(line.commission_payable, 0.0)
        self.assertEqual(line.discount_amount, 0.0)

        deduction_type = self.env["cc.textile.small.bill.deduction.type"].search([], limit=1)
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 0.0,
            "method": "cash",
            "deduction_ids": [Command.create({"type_id": deduction_type.id, "amount": 1000.0})],
        })
        self.assertEqual(cash_invoice.payment_state, "paid")
        self.assertTrue(line.payment_completed)
        self.assertEqual(line.discount_amount, 1000.0)
        self.assertAlmostEqual(line.discount_percent, 10.0)
        self.assertEqual(line.commission_amount, 180.0)  # 2% of 9,000
        self.assertEqual(line.commission_payable, 180.0)
