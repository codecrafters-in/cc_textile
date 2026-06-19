from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang


class CcTextileSmallBillStatementWizard(models.TransientModel):
    _inherit = "cc.textile.small.bill.statement.wizard"

    send_whatsapp = fields.Boolean(string="Send on WhatsApp")
    whatsapp_available = fields.Boolean(compute="_compute_whatsapp_available")

    @api.depends("partner_id")
    def _compute_whatsapp_available(self):
        for wizard in self:
            wizard.whatsapp_available = bool(
                wizard.partner_id._cc_textile_statement_whatsapp_numbers()
            )

    def _cc_textile_send(self):
        super()._cc_textile_send()
        if self.send_whatsapp:
            self._cc_textile_send_whatsapp()

    def _cc_textile_send_whatsapp(self):
        self.ensure_one()
        numbers = self.partner_id._cc_textile_statement_whatsapp_numbers()
        if not numbers:
            raise UserError(_("Neither the customer nor the agent has a WhatsApp number on file."))
        report = self.env["cc.wp.reports"].sudo()._get_report("small_bill_statement")
        if not report:
            raise UserError(_("The WhatsApp statement template (small_bill_statement) is not configured."))
        attachment = self._cc_textile_statement_attachment()
        report.send(
            self.partner_id,
            values=self._cc_textile_statement_whatsapp_values(),
            attachments=attachment,
            numbers=numbers,
        )

    def _cc_textile_statement_whatsapp_values(self):
        self.ensure_one()
        partner = self.partner_id
        data = self._get_report_data()
        count = 0
        due = 0.0
        if data["include_invoices"]:
            invoices = partner._cc_textile_statement_open_invoices()
            count += len(invoices)
            due += sum(invoices.mapped("amount_residual_signed"))
        if data["include_small_bills"]:
            bills = partner._cc_textile_outstanding_small_invoices()
            count += len(bills)
            due += sum(bills.mapped("remaining_amount"))
        return {
            "2": str(count),
            "3": formatLang(self.env, due, currency_obj=partner.currency_id),
        }
