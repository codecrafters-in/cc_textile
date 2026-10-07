from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "cc_textile_agent_statement")
class TestAgentStatement(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for xmlid in ("cc_textile_agent_commission.group_agent_commission_enabled",
                      "cc_textile_small_bills.group_small_bills_enabled"):
            cls.env.ref(xmlid).write({"user_ids": [Command.link(cls.env.user.id)]})
        cls.env.registry.clear_cache("groups")

        cls.agent = cls.env["cc.textile.agent"].create({
            "partner_id": cls.env["res.partner"].create({"name": "Statement Agent"}).id,
        })
        cls.other_agent = cls.env["cc.textile.agent"].create({
            "partner_id": cls.env["res.partner"].create({"name": "Other Agent"}).id,
        })
        cls.customer = cls.env["res.partner"].create({
            "name": "Agent Customer", "cc_textile_agent_id": cls.agent.id,
        })
        cls.paid_customer = cls.env["res.partner"].create({
            "name": "Paid Customer", "cc_textile_agent_id": cls.agent.id,
        })
        cls.foreign_customer = cls.env["res.partner"].create({
            "name": "Foreign Customer", "cc_textile_agent_id": cls.other_agent.id,
        })
        cls.product = cls.env["product.product"].create({
            "name": "Statement Product",
            "sale_ok": True,
            "type": "service",
            "invoice_policy": "order",
            "taxes_id": [Command.clear()],
        })

    def _invoice(self, partner, amount, paid=0.0):
        move = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "invoice_date": fields.Date.to_date("2026-09-01"),
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id,
                "quantity": 1,
                "price_unit": amount,
                "tax_ids": [Command.clear()],
            })],
        })
        move.action_post()
        if paid:
            self.env["account.payment.register"].with_context(
                active_model="account.move", active_ids=move.ids,
            ).create({"amount": paid, "payment_date": fields.Date.to_date("2026-09-15")})._create_payments()
        return move

    def _cash_bill(self, partner, price):
        order = self.env["sale.order"].create({
            "partner_id": partner.id,
            "cc_textile_full_cash": True,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1,
                "price_unit": price,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        action = order.action_cc_textile_create_cash_bill()
        self.env[action["res_model"]].with_context(action.get("context", {})).create({
            "lr_no": "LR-1",
        }).action_confirm()
        return order._cc_textile_standalone_small_invoices()

    def test_invoice_rows_only_pending_and_only_agent_customers(self):
        pending = self._invoice(self.customer, 1000.0, paid=400.0)
        self._invoice(self.paid_customer, 500.0, paid=500.0)
        self._invoice(self.foreign_customer, 700.0)

        data = self.agent._cc_textile_statement_data(include_invoices=True, include_small_bills=False)

        self.assertEqual([c["partner"] for c in data["customers"]], [self.customer])
        row = data["customers"][0]["invoices"][0]
        self.assertEqual(row["number"], pending.name)
        self.assertEqual(row["date"], fields.Date.to_date("2026-09-01"))
        self.assertEqual(row["payment_date"], fields.Date.to_date("2026-09-15"))
        self.assertEqual((row["total"], row["received"], row["pending"]), (1000.0, 400.0, 600.0))
        self.assertEqual(data["grand_totals"], {"total": 1000.0, "received": 400.0, "pending": 600.0})
        self.assertFalse(data["customers"][0]["small_bills"])

    def test_small_bill_deductions_count_as_received(self):
        bill = self._cash_bill(self.customer, 1000.0)
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": bill.id,
            "amount": 600.0,
            "method": "cash",
            "date": fields.Date.to_date("2026-09-20"),
            "deduction_ids": [Command.create({
                "type_id": self.env.ref("cc_textile_small_bills.deduction_type_aadat").id,
                "amount": 100.0,
            })],
        })

        invoices_only = self.agent._cc_textile_statement_data(True, False)
        self.assertFalse(invoices_only["customers"], "small bills must stay out unless selected")

        data = self.agent._cc_textile_statement_data(include_invoices=False, include_small_bills=True)
        row = data["customers"][0]["small_bills"][0]
        self.assertEqual((row["total"], row["received"], row["pending"]), (1000.0, 700.0, 300.0))
        self.assertEqual(row["payment_date"], fields.Date.to_date("2026-09-20"))
        self.assertEqual(data["small_bill_totals"]["pending"], 300.0)

    def test_both_sections_and_pdf_render(self):
        self._invoice(self.customer, 1000.0, paid=400.0)
        self._cash_bill(self.customer, 500.0)

        data = self.agent._cc_textile_statement_data(True, True)
        self.assertEqual(data["grand_totals"], {"total": 1500.0, "received": 400.0, "pending": 1100.0})
        self.assertEqual((data["invoice_count"], data["small_bill_count"]), (1, 1))

        html, _fmt = self.env["ir.actions.report"].with_context(
            cc_agent_stmt_include_invoices=True, cc_agent_stmt_include_small_bills=True,
        )._render_qweb_html("cc_textile_agent_statement.action_report_agent_statement", self.agent.ids)
        html = html.decode()
        self.assertIn("Agent Outstanding Statement", html)
        self.assertIn("Agent Customer", html)
        self.assertIn("Order Form", html)
        self.assertNotIn("Foreign Customer", html)

    def test_wizard_defaults_download_and_send_without_contact(self):
        self._invoice(self.customer, 1000.0)
        wizard = self.env["cc.textile.agent.statement.wizard"].with_context(
            active_model="cc.textile.agent", active_ids=self.agent.ids,
        ).create({})
        self.assertEqual(wizard.agent_ids, self.agent)
        self.assertTrue(wizard.include_invoices)
        self.assertFalse(wizard.include_small_bills)
        self.assertFalse(wizard.send_whatsapp, "WhatsApp is opt-in")
        self.assertFalse(wizard.send_email)
        with self.assertRaises(UserError):
            wizard.action_send()  # no channel ticked: nothing is sent

        action = wizard.action_print()
        note = self.agent.message_ids[:1]
        self.assertIn("downloaded (not sent)", note.body)
        self.assertTrue(note.attachment_ids)
        self.assertTrue(note.subtype_id == self.env.ref("mail.mt_note"))
        # Without a company document layout Odoo first opens the layout configurator
        # and carries the report action in its context.
        report_action = action.get("context", {}).get("report_action", action)
        self.assertEqual(report_action["report_name"], "cc_textile_agent_statement.report_agent_statement")
        self.assertTrue(report_action["context"]["cc_agent_stmt_include_invoices"])
        self.assertFalse(report_action["context"]["cc_agent_stmt_include_small_bills"])

        # WhatsApp ticked but the agent has no phone: nothing can be sent.
        wizard.send_whatsapp = True
        self.assertEqual(wizard.missing_phone_agent_ids, self.agent)
        with self.assertRaises(UserError):
            wizard.action_send()

        nothing = self.env["cc.textile.agent.statement.wizard"].create({
            "agent_ids": [Command.set(self.other_agent.ids)],
        })
        with self.assertRaises(UserError):
            nothing.action_print()

    def test_email_send_posts_on_agent(self):
        self._invoice(self.customer, 1000.0)
        self.agent.partner_id.email = "agent@example.com"
        wizard = self.env["cc.textile.agent.statement.wizard"].create({
            "agent_ids": [Command.set(self.agent.ids)],
            "send_whatsapp": False,
            "send_email": True,
        })
        result = wizard.action_send()
        self.assertEqual(result["params"]["type"], "success")
        message = self.agent.message_ids[:1]
        self.assertIn("Outstanding statement sent", message.body)
        self.assertTrue(message.attachment_ids)

    def test_whatsapp_send_uses_customer_statement_template(self):
        self._invoice(self.customer, 1000.0, paid=400.0)
        self.agent.partner_id.phone = "+91 98765 43210"
        report = self.env.ref("cc_textile_whatsapp_small_bill.report_small_bill_statement")
        wizard = self.env["cc.textile.agent.statement.wizard"].create({
            "agent_ids": [Command.set(self.agent.ids)],
            "send_whatsapp": True,
        })
        with patch.object(type(report), "send", autospec=True) as send:
            result = wizard.action_send()
        send.assert_called_once()
        called_report, record = send.call_args.args[:2]
        kwargs = send.call_args.kwargs
        self.assertEqual(called_report, report)
        self.assertEqual(record, self.agent.partner_id)
        self.assertEqual(kwargs["values"]["2"], "1")
        self.assertIn("600", kwargs["values"]["3"])
        self.assertEqual(kwargs["numbers"], [self.agent.partner_id._whatsapp_phone()])
        self.assertTrue(kwargs["attachments"])
        self.assertEqual(result["params"]["type"], "success")
        self.assertIn("sent by WhatsApp", self.agent.message_ids[:1].body)

    def test_requires_agent_commission_access(self):
        user = new_test_user(self.env, login="cc_agent_stmt_no_access", groups="sales_team.group_sale_manager")
        with self.assertRaises(AccessError):
            self.agent.with_user(user)._cc_textile_ensure_statement_access()
        with self.assertRaises(AccessError):
            self.env["cc.textile.agent.statement.wizard"].with_user(user).default_get(["agent_ids"])
