from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.pdf import merge_pdf


class CcTextileSmallInvoice(models.Model):
    _inherit = "cc.textile.small.invoice"

    cc_textile_whatsapp_attachment_ids = fields.Many2many(
        "ir.attachment",
        "cc_textile_small_invoice_wp_attachment_rel",
        "small_invoice_id",
        "attachment_id",
        string="WhatsApp Documents",
        domain=[("mimetype", "=", "application/pdf")],
        help="Extra PDF documents (e.g. the LR receipt / transporter slip) merged "
        "with the cash bill order form and sent to the customer on WhatsApp.",
    )

    def action_cc_textile_send_whatsapp(self):
        """Send the cash bill order form (merged with the dispatch documents) to
        BOTH the customer and the agent on WhatsApp — the standalone-cash-bill
        twin of the invoice dispatch button."""
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if self.account_move_id:
            raise UserError(_("This small bill has a customer invoice — send it from the invoice instead."))
        if self.state not in ("confirmed", "done"):
            raise UserError(_("Confirm the cash bill before sending it on WhatsApp."))
        numbers = self._cc_textile_cash_whatsapp_numbers()
        if not numbers:
            raise UserError(_("Neither the customer nor the agent has a WhatsApp number on file."))
        report = self.env["cc.wp.reports"].sudo()._get_report("invoice_dispatch")
        if not report:
            raise UserError(_("The WhatsApp invoice template (invoice_dispatch) is not configured."))
        attachment = self._cc_textile_cash_whatsapp_pdf()
        report.send(
            self,
            values=self._cc_textile_cash_whatsapp_values(),
            attachments=attachment,
            numbers=numbers,
        )
        return True

    def _cc_textile_cash_whatsapp_numbers(self):
        """Customer + agent WhatsApp numbers (blanks dropped; engine dedupes)."""
        self.ensure_one()
        numbers = []
        customer = self.partner_id._whatsapp_phone()
        if customer:
            numbers.append(customer)
        agent = self.sale_order_id.cc_textile_agent_id
        agent_number = agent.partner_id._whatsapp_phone() if agent and agent.partner_id else False
        if agent_number:
            numbers.append(agent_number)
        return numbers

    def _cc_textile_cash_whatsapp_values(self):
        self.ensure_one()
        return {
            "order": self.sale_order_id.name or "",
            "lr": self.cc_textile_lr_no or "",
            "transport": self.cc_textile_transport_partner_name or "",
            "packages": str(self.cc_textile_package_count or 0),
        }

    def _cc_textile_cash_merged_pdf(self):
        """Single PDF (bytes) = CH order form + the LR/dispatch documents,
        merged in that order (there is no tax invoice for a standalone cash
        bill)."""
        self.ensure_one()
        Report = self.env["ir.actions.report"].sudo()
        ch_pdf, _dummy = Report._render_qweb_pdf(
            "cc_textile_invoice_print.action_report_ch_order_form", self.ids,
        )
        pdfs = [ch_pdf]
        for att in self.cc_textile_whatsapp_attachment_ids:
            if att.mimetype == "application/pdf" and att.raw:
                pdfs.append(att.raw)
        return merge_pdf(pdfs) if len(pdfs) > 1 else ch_pdf

    def _cc_textile_cash_whatsapp_pdf(self):
        """The merged PDF as a persisted attachment (Interakt fetches by URL)."""
        self.ensure_one()
        return self.env["ir.attachment"].sudo().create({
            "name": "%s.pdf" % (self.name or "Cash Bill").replace("/", "_"),
            "type": "binary",
            "raw": self._cc_textile_cash_merged_pdf(),
            "res_model": "cc.textile.small.invoice",
            "res_id": self.id,
            "mimetype": "application/pdf",
        })
