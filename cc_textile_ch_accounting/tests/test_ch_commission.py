from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_ch_accounting")
class TestChCommission(TransactionCase):
    """Commission payouts follow the vendor-bill flow inside the CH books."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for xmlid in (
            "cc_textile_ch_accounting.group_ch_accounts",
            "cc_textile_agent_commission.group_agent_commission_enabled",
            "cc_textile_small_bills.group_small_bills_enabled",
            "sales_team.group_sale_manager",
        ):
            cls.env.ref(xmlid).write({"user_ids": [Command.link(cls.env.user.id)]})
        cls.env.registry.clear_cache("groups")
        cls.books = cls.env.company._cc_ch_books()
        customer_type = cls.env["cc.textile.customer.type"].create({"name": "CH Comm Type", "code": "CH-COMM"})
        cls.agent_partner = cls.env["res.partner"].create({"name": "CH Books Agent"})
        cls.agent = cls.env["cc.textile.agent"].create({"partner_id": cls.agent_partner.id, "default_commission_percent": 2.0})
        cls.customer = cls.env["res.partner"].create({
            "name": "CH Comm Customer",
            "cc_textile_customer_type_id": customer_type.id,
            "cc_textile_agent_id": cls.agent.id,
        })
        cls.product = cls.env["product.product"].create({
            "name": "CH Comm Product", "sale_ok": True, "type": "service",
            "invoice_policy": "order", "lst_price": 300.0, "taxes_id": [Command.clear()],
        })

    def _payable_commission(self):
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_uom_qty": 2.0, "price_unit": 300.0, "tax_ids": [Command.clear()]})],
        })
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        self.env["account.payment.register"].with_context(active_model="account.move", active_ids=invoice.ids).create({}).action_create_payments()
        return invoice

    def test_payout_is_booked_like_a_vendor_bill_and_paid_from_ch_cash(self):
        self._payable_commission()
        payout = self.env["cc.textile.agent.commission.payout"].create({"agent_id": self.agent.id})
        self.assertEqual(payout.total_amount, 12.0)
        self.assertFalse(payout.cc_ch_move_id, "a draft payout is not booked")
        payout.action_confirm()

        bill = payout.cc_ch_move_id
        self.assertEqual(bill.state, "posted")
        self.assertEqual(bill.journal_id, self.books.cc_ch_purchase_journal_id)
        expense = bill.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_commission_account_id)
        creditor = bill.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_payable_account_id)
        self.assertEqual(expense.debit, 12.0)
        self.assertEqual(creditor.credit, 12.0)
        self.assertEqual(creditor.partner_id, self.agent_partner)
        self.agent_partner.invalidate_recordset()
        self.assertEqual(self.agent_partner.cc_ch_payable, 12.0)

        payout._register_payment({"amount": 5.0, "method": "cash"})
        cash_payment = payout.payment_ids.filtered(lambda p: p.method == "cash")
        cash_line = cash_payment.cc_ch_move_id.line_ids.filtered(lambda l: l.account_id == self.books.cc_ch_cash_account_id)
        self.assertEqual(cash_line.credit, 5.0)
        payout._register_payment({"amount": 7.0, "method": "upi"})
        self.assertEqual(payout.state, "paid")
        upi_payment = payout.payment_ids.filtered(lambda p: p.method == "upi")
        self.assertEqual(upi_payment.cc_ch_move_id.journal_id, self.books.cc_ch_bank_journal_id)
        self.assertTrue(creditor.reconciled)
        self.agent_partner.invalidate_recordset()
        self.assertEqual(self.agent_partner.cc_ch_payable, 0.0)

        payout.action_cancel()
        self.assertEqual(bill.state, "cancel")
        self.assertEqual(set(payout.payment_ids.cc_ch_move_id.mapped("state")), {"cancel"})

    def test_commission_booking_can_be_switched_off(self):
        self.books.cc_ch_book_commission = False
        self._payable_commission()
        payout = self.env["cc.textile.agent.commission.payout"].create({"agent_id": self.agent.id})
        payout.action_confirm()
        payout._register_payment({"amount": 12.0, "method": "cash"})
        self.assertFalse(payout.cc_ch_move_id)
        self.assertFalse(payout.payment_ids.cc_ch_move_id)
