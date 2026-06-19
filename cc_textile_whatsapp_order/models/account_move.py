from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.pdf import merge_pdf


class AccountMove(models.Model):
    _inherit = "account.move"

    cc_textile_whatsapp_attachment_ids = fields.Many2many(
        "ir.attachment",
        "cc_textile_move_whatsapp_attachment_rel",
        "move_id",
        "attachment_id",
        string="WhatsApp Documents",
        domain=[("mimetype", "=", "application/pdf")],
        help="Extra PDF documents (e.g. the LR receipt / transporter slip) merged "
        "with the invoice and sent to the customer on WhatsApp.",
    )

    def action_cc_textile_send_whatsapp(self):
        """Send the invoice (merged with the CH order form + dispatch documents)
        to BOTH the customer and the agent on WhatsApp."""
        self.ensure_one()
        if self.move_type != "out_invoice":
            raise UserError(_("WhatsApp dispatch is only available on customer invoices."))
        if self.state != "posted":
            raise UserError(_("Post the invoice before sending it on WhatsApp."))
        numbers = self._cc_textile_invoice_whatsapp_numbers()
        if not numbers:
            raise UserError(_("Neither the customer nor the agent has a WhatsApp number on file."))
        report = self.env["cc.wp.reports"].sudo()._get_report("invoice_dispatch")
        if not report:
            raise UserError(_("The WhatsApp invoice template (invoice_dispatch) is not configured."))
        attachment = self._cc_textile_invoice_whatsapp_pdf()
        report.send(
            self,
            values=self._cc_textile_invoice_whatsapp_values(),
            attachments=attachment,
            numbers=numbers,
        )
        return True

    def _cc_textile_invoice_whatsapp_numbers(self):
        """Customer + agent WhatsApp numbers (blanks dropped; engine dedupes)."""
        self.ensure_one()
        numbers = []
        customer = self.partner_id._whatsapp_phone()
        if customer:
            numbers.append(customer)
        agent = self._cc_textile_invoice_agent()
        agent_number = agent.partner_id._whatsapp_phone() if agent and agent.partner_id else False
        if agent_number:
            numbers.append(agent_number)
        return numbers

    def _cc_textile_invoice_whatsapp_values(self):
        self.ensure_one()
        order_name = ", ".join(self.line_ids.sale_line_ids.order_id.mapped("name"))
        return {
            "order": order_name or self.invoice_origin or "",
            "lr": self.cc_textile_lr_no or "",
            "transport": self.cc_textile_transport_mode_id.display_name or "",
            "packages": str(self.cc_textile_package_count or 0),
        }

    def _cc_textile_invoice_whatsapp_pdf(self):
        """Single PDF = TAX INVOICE + CH order form (when the invoice has small
        bills) + the LR/dispatch documents, merged in that order."""
        self.ensure_one()
        Report = self.env["ir.actions.report"].sudo()
        invoice_pdf, _dummy = Report._render_qweb_pdf("account.account_invoices", self.ids)
        pdfs = [invoice_pdf]
        bills = self.cc_textile_small_invoice_ids.filtered(
            lambda s: s.state in ("confirmed", "done")
        )
        if bills:
            ch_pdf, _dummy = Report._render_qweb_pdf(
                "cc_textile_invoice_print.action_report_ch_order_form", bills.ids,
            )
            pdfs.append(ch_pdf)
        for att in self.cc_textile_whatsapp_attachment_ids:
            if att.mimetype == "application/pdf" and att.raw:
                pdfs.append(att.raw)
        merged = merge_pdf(pdfs) if len(pdfs) > 1 else invoice_pdf
        return self.env["ir.attachment"].sudo().create({
            "name": "%s.pdf" % (self.name or "Invoice").replace("/", "_"),
            "type": "binary",
            "raw": merged,
            "res_model": "account.move",
            "res_id": self.id,
            "mimetype": "application/pdf",
        })
