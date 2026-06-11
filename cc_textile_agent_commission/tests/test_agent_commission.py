from odoo import Command
from odoo.tests import TransactionCase, tagged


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

    def _pay_invoice(self, invoice):
        if invoice.state == "draft":
            invoice.action_post()
        self.env["account.payment.register"].with_context(
            active_model="account.move",
            active_ids=invoice.ids,
        ).create({}).action_create_payments()

    def _create_invoice_with_small_bill(self, order, billed_amount=360.0):
        original_amount = sum(order.order_line.filtered(lambda line: not line.display_type).mapped("price_subtotal"))
        discount = (original_amount - billed_amount) / original_amount * 100.0
        order.write({"cc_textile_small_bill_discount": discount})
        return order._create_invoices()

    def test_paid_invoice_creates_agent_commission_line(self):
        order = self._create_order()
        invoice = order._create_invoices()

        self._pay_invoice(invoice)

        line = self.env["cc.textile.agent.commission.line"].search([
            ("account_move_id", "=", invoice.id),
            ("source_type", "=", "invoice"),
        ])
        self.assertEqual(len(line), 1)
        self.assertEqual(line.agent_id, self.agent)
        self.assertEqual(line.partner_id, self.customer)
        self.assertEqual(line.base_amount, 600.0)
        self.assertEqual(line.commission_percent, 2.0)
        self.assertEqual(line.commission_amount, 12.0)
        self.assertFalse(line.payout_id)

    def test_small_invoice_waits_for_both_payments_and_combines_amount(self):
        order = self._create_order()
        invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)

        self._pay_invoice(invoice)
        small_invoice = invoice.cc_textile_small_invoice_ids
        lines = self.env["cc.textile.agent.commission.line"].search([
            ("account_move_id", "=", invoice.id),
        ])
        self.assertFalse(lines)

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": small_invoice.total_amount,
            "method": "cash",
        })

        lines = self.env["cc.textile.agent.commission.line"].search([
            ("account_move_id", "=", invoice.id),
        ])
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines.source_type, "invoice")
        self.assertEqual(sum(lines.mapped("base_amount")), 600.0)
        self.assertEqual(sum(lines.mapped("commission_amount")), 12.0)

    def test_small_invoice_payment_waits_for_real_invoice_payment(self):
        order = self._create_order()
        invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": small_invoice.total_amount,
            "method": "cash",
        })
        lines = self.env["cc.textile.agent.commission.line"].search([
            ("account_move_id", "=", invoice.id),
        ])
        self.assertFalse(lines)

        self._pay_invoice(invoice)

        lines = self.env["cc.textile.agent.commission.line"].search([
            ("account_move_id", "=", invoice.id),
        ])
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines.source_type, "invoice")
        self.assertEqual(lines.base_amount, 600.0)
        self.assertEqual(lines.commission_amount, 12.0)

    def test_payout_batches_lines_without_accounting_move(self):
        order = self._create_order()
        invoice = order._create_invoices()
        self._pay_invoice(invoice)
        line = self.env["cc.textile.agent.commission.line"].search([
            ("account_move_id", "=", invoice.id),
            ("source_type", "=", "invoice"),
        ])
        move_count = self.env["account.move"].search_count([])
        self.assertEqual(line.amount_paid, 0.0)
        self.assertEqual(line.amount_pending, 12.0)
        self.assertEqual(line.amount_available, 12.0)
        self.assertEqual(line.amount_in_payout, 0.0)

        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        self.assertEqual(payout.line_ids, line)
        self.assertEqual(line.amount_paid, 0.0)
        self.assertEqual(line.amount_pending, 12.0)
        self.assertEqual(line.amount_available, 0.0)
        self.assertEqual(line.amount_in_payout, 12.0)
        payout.action_confirm()
        payment = self.env["cc.textile.agent.commission.payout.payment"].create({
            "payout_id": payout.id,
            "amount": 6.0,
            "method": "cash",
        })

        self.assertEqual(payment.state, "active")
        self.assertEqual(payout.state, "partial")
        self.assertEqual(line.payout_id, payout)
        self.assertEqual(payout.paid_amount, 6.0)
        self.assertEqual(payout.balance_amount, 6.0)
        self.assertEqual(line.amount_paid, 0.0)
        self.assertEqual(line.amount_pending, 12.0)
        self.assertEqual(line.amount_available, 0.0)
        self.assertEqual(line.amount_in_payout, 12.0)
        self.env["cc.textile.agent.commission.payout.payment"].create({
            "payout_id": payout.id,
            "amount": 6.0,
            "method": "upi",
        })
        self.assertEqual(payout.state, "paid")
        self.assertEqual(payout.total_amount, 12.0)
        self.assertEqual(line.amount_paid, 12.0)
        self.assertEqual(line.amount_pending, 0.0)
        self.assertEqual(line.amount_available, 0.0)
        self.assertEqual(line.amount_in_payout, 0.0)
        self.assertEqual(self.env["account.move"].search_count([]), move_count)

    def test_payout_removed_draft_line_is_available_again(self):
        order = self._create_order()
        invoice = order._create_invoices()
        self._pay_invoice(invoice)
        line = self.env["cc.textile.agent.commission.line"].search([
            ("account_move_id", "=", invoice.id),
            ("source_type", "=", "invoice"),
        ])

        payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        payout.write({"line_ids": [Command.unlink(line.id)]})

        self.assertFalse(line.payout_id)
        second_payout = self.env["cc.textile.agent.commission.payout"].create({
            "agent_id": self.agent.id,
        })
        self.assertIn(line, second_payout.line_ids)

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
