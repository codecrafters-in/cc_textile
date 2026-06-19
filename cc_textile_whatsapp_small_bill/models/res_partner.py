from datetime import timedelta

from odoo import api, fields, models
from odoo.tools.misc import formatLang


class ResPartner(models.Model):
    _inherit = "res.partner"

    cc_textile_stmt_followup_last = fields.Date(
        string="Last Statement Follow-up",
        copy=False,
        help="Date the last automatic WhatsApp statement follow-up was sent to this customer.",
    )

    # ------------------------------------------------------------------
    # Statement WhatsApp send (customer + agent)
    # ------------------------------------------------------------------
    def _cc_textile_statement_whatsapp_numbers(self):
        """Customer + that customer's agent WhatsApp numbers (blanks dropped)."""
        self.ensure_one()
        numbers = []
        customer = self._whatsapp_phone()
        if customer:
            numbers.append(customer)
        agent = self.cc_textile_agent_id
        agent_number = agent.partner_id._whatsapp_phone() if agent and agent.partner_id else False
        if agent_number:
            numbers.append(agent_number)
        return numbers

    def _cc_textile_statement_whatsapp_values(self, include_invoices=True, include_small_bills=True):
        self.ensure_one()
        count = 0
        due = 0.0
        if include_invoices:
            invoices = self._cc_textile_statement_open_invoices()
            count += len(invoices)
            due += sum(invoices.mapped("amount_residual_signed"))
        if include_small_bills:
            bills = self._cc_textile_outstanding_small_invoices()
            count += len(bills)
            due += sum(bills.mapped("remaining_amount"))
        return {
            "2": str(count),
            "3": formatLang(self.env, due, currency_obj=self.currency_id),
        }

    def _cc_textile_statement_attachment(self, include_invoices=True, include_small_bills=True):
        self.ensure_one()
        pdf, _dummy = self.env["ir.actions.report"].sudo().with_context(
            cc_stmt_include_invoices=include_invoices,
            cc_stmt_include_small_bills=include_small_bills,
            cc_textile_force_small_bills=True,
        )._render_qweb_pdf("cc_textile_small_bills.action_report_small_bill_statement", self.ids)
        return self.env["ir.attachment"].sudo().create({
            "name": "Statement - %s.pdf" % (self.name or "Customer").replace("/", "_"),
            "type": "binary",
            "raw": pdf,
            "res_model": "res.partner",
            "res_id": self.id,
            "mimetype": "application/pdf",
        })

    def _cc_textile_send_statement_whatsapp(self, include_invoices=True, include_small_bills=True):
        """Send the customer statement on WhatsApp to the customer and its agent.
        Returns True if at least one message was queued."""
        self.ensure_one()
        numbers = self._cc_textile_statement_whatsapp_numbers()
        if not numbers:
            return False
        report = self.env["cc.wp.reports"].sudo()._get_report("small_bill_statement")
        if not report:
            return False
        attachment = self._cc_textile_statement_attachment(include_invoices, include_small_bills)
        report.send(
            self,
            values=self._cc_textile_statement_whatsapp_values(include_invoices, include_small_bills),
            attachments=attachment,
            numbers=numbers,
        )
        return True

    # ------------------------------------------------------------------
    # Custom follow-up runner (daily cron)
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_run_statement_followup(self):
        """Our own follow-up: for customers with an invoice overdue by the grace
        period, WhatsApp the full statement (invoices + Order Performa) to the
        customer and the agent, then repeat on the configured cadence. No-op
        until enabled in Settings; stays silent for paid customers."""
        Param = self.env["ir.config_parameter"].sudo()
        if Param.get_param("cc_textile_stmt_followup.enabled") != "True":
            return
        grace = int(Param.get_param("cc_textile_stmt_followup.grace_days") or 0)
        repeat = max(1, int(Param.get_param("cc_textile_stmt_followup.repeat_days") or 7))
        today = fields.Date.context_today(self)
        cutoff = today - timedelta(days=grace)
        overdue_moves = self.env["account.move"].sudo().search([
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "!=", False),
            ("invoice_date_due", "<=", cutoff),
        ])
        for partner in overdue_moves.mapped("commercial_partner_id"):
            last = partner.cc_textile_stmt_followup_last
            if last and (today - last).days < repeat:
                continue
            if partner.sudo()._cc_textile_send_statement_whatsapp(
                include_invoices=True, include_small_bills=True
            ):
                partner.sudo().cc_textile_stmt_followup_last = today
