from odoo import _, fields, models
from odoo.exceptions import UserError


class CcTextileSmallBillStatementWizard(models.TransientModel):
    _name = "cc.textile.small.bill.statement.wizard"
    _description = "Send Customer Statement"

    partner_id = fields.Many2one("res.partner", string="Customer", required=True, readonly=True)
    currency_id = fields.Many2one(related="partner_id.currency_id", readonly=True)

    include_invoices = fields.Boolean(string="Include Invoices", default=True)
    include_small_bills = fields.Boolean(string="Include Small Bills")

    invoice_due_total = fields.Monetary(
        related="partner_id.credit", currency_field="currency_id", readonly=True,
        string="Invoices Outstanding",
    )
    due_total = fields.Monetary(
        related="partner_id.cc_textile_small_bill_due_total",
        currency_field="currency_id",
        string="Small Bills Outstanding",
        readonly=True,
    )

    send_email = fields.Boolean(string="Send by Email", default=True)
    recipient_ids = fields.Many2many("res.partner", string="Recipients")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _get_report_data(self):
        self.ensure_one()
        can_ch = self.env["res.config.settings"]._cc_textile_small_bills_enabled()
        return {
            "include_invoices": self.include_invoices,
            "include_small_bills": self.include_small_bills and can_ch,
        }

    def _cc_textile_check_scope(self):
        self.ensure_one()
        data = self._get_report_data()
        if not data["include_invoices"] and not data["include_small_bills"]:
            raise UserError(_("Select at least one section to include in the statement."))
        has_wt = data["include_invoices"] and self.partner_id._cc_textile_statement_open_invoices()
        has_ch = data["include_small_bills"] and self.partner_id._cc_textile_outstanding_small_invoices()
        if not has_wt and not has_ch:
            raise UserError(_("The customer has nothing outstanding in the selected section(s)."))
        return data

    def _cc_textile_render_statement_pdf(self):
        self.ensure_one()
        data = self._get_report_data()
        pdf, _dummy = self.env["ir.actions.report"].with_context(
            cc_stmt_include_invoices=data["include_invoices"],
            cc_stmt_include_small_bills=data["include_small_bills"],
        )._render_qweb_pdf(
            "cc_textile_small_bills.action_report_small_bill_statement",
            self.partner_id.ids,
        )
        return pdf

    def _cc_textile_statement_attachment(self):
        self.ensure_one()
        return self.env["ir.attachment"].create({
            "name": "Statement - %s.pdf" % (self.partner_id.name or "Customer").replace("/", "_"),
            "type": "binary",
            "raw": self._cc_textile_render_statement_pdf(),
            "res_model": "res.partner",
            "res_id": self.partner_id.id,
            "mimetype": "application/pdf",
        })

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_send(self):
        self.ensure_one()
        self._cc_textile_check_scope()
        self._cc_textile_send()
        return {"type": "ir.actions.act_window_close"}

    def action_print(self):
        self.ensure_one()
        data = self._cc_textile_check_scope()
        return self.partner_id._cc_textile_statement_action(
            data["include_invoices"], data["include_small_bills"]
        )

    def _cc_textile_send(self):
        """Dispatch the statement through the enabled channels.

        Bridge modules (e.g. WhatsApp) extend this to add channels.
        """
        self.ensure_one()
        if self.send_email:
            self._cc_textile_send_email()

    def _cc_textile_send_email(self):
        self.ensure_one()
        recipients = self.recipient_ids or self.partner_id
        if not any(recipient.email for recipient in recipients):
            raise UserError(_("None of the selected recipients has an email address."))
        attachment = self._cc_textile_statement_attachment()
        template = self.env.ref("cc_textile_small_bills.mail_template_small_bill_statement")
        template.send_mail(
            self.partner_id.id,
            force_send=True,
            email_values={
                "partner_ids": recipients.ids,
                "attachment_ids": [(6, 0, attachment.ids)],
            },
        )
