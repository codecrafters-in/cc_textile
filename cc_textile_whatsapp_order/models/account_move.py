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
        """Send the invoice + dispatch documents to the customer on WhatsApp."""
        self.ensure_one()
        if self.move_type != "out_invoice":
            raise UserError(_("WhatsApp dispatch is only available on customer invoices."))
        if self.state != "posted":
            raise UserError(_("Post the invoice before sending it on WhatsApp."))
        if not self.partner_id._whatsapp_phone():
            raise UserError(_("This customer has no WhatsApp number on file."))
        report = self.env["cc.wp.reports"].sudo()._get_report("invoice_dispatch")
        if not report:
            raise UserError(_("The WhatsApp invoice template (invoice_dispatch) is not configured."))
        attachment = self._cc_textile_invoice_whatsapp_pdf()
        report.send(self, values=self._cc_textile_invoice_whatsapp_values(), attachments=attachment)
        return True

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
        """Merge the invoice PDF with the extra dispatch PDFs into one attachment."""
        self.ensure_one()
        invoice_pdf, _dummy = self.env["ir.actions.report"].sudo()._render_qweb_pdf(
            "account.account_invoices", self.ids,
        )
        pdfs = [invoice_pdf]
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
