import logging

from odoo import models

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # ------------------------------------------------------------------
    # WhatsApp helpers
    # ------------------------------------------------------------------
    def _cc_textile_order_now_whatsapp(self, code, values=None, with_pdf=False):
        """Best-effort WhatsApp send for a website order; never blocks the flow.

        ``code`` is the cc.wp.reports code. When ``with_pdf`` is set, the order
        PDF is generated and attached to the (document-header) template.
        """
        if "cc.wp.reports" not in self.env:
            _logger.warning(
                "cc_textile_whatsapp_order: cc.wp.reports model not available — "
                "skipping WhatsApp '%s'. Is cc_textile_whatsapp installed?", code,
            )
            return
        report = self.env["cc.wp.reports"].sudo()._get_report(code)
        if not report:
            _logger.warning(
                "cc_textile_whatsapp_order: no WhatsApp report found for code '%s' — "
                "skipping. Upgrade cc_textile_whatsapp_order so the report records load.",
                code,
            )
            return
        for order in self:
            if not order.partner_id._whatsapp_phone():
                _logger.warning(
                    "cc_textile_whatsapp_order: %s (order %s) has no WhatsApp number — "
                    "skipping '%s'. Add a phone/mobile to the customer.",
                    order.partner_id.display_name, order.name, code,
                )
                continue
            try:
                attachment = order._cc_textile_order_now_whatsapp_pdf() if with_pdf else None
                report.send(order, values=values, attachments=attachment)
                _logger.info(
                    "cc_textile_whatsapp_order: queued WhatsApp '%s' for %s to %s",
                    code, order.name, order.partner_id._whatsapp_phone(),
                )
            except Exception:  # noqa: BLE001 - notifications must never break the flow
                _logger.exception(
                    "cc_textile_whatsapp_order: WhatsApp '%s' send failed for %s",
                    code, order.name,
                )

    def _cc_textile_order_now_whatsapp_pdf(self):
        """Render the order PDF into a persisted attachment Interakt can fetch."""
        self.ensure_one()
        pdf_content, _dummy = self.env["ir.actions.report"].sudo()._render_qweb_pdf(
            "sale.action_report_saleorder", self.ids,
        )
        return self.env["ir.attachment"].sudo().create({
            "name": "%s.pdf" % (self.name or "Order").replace("/", "_"),
            "type": "binary",
            "raw": pdf_content,
            "res_model": "sale.order",
            "res_id": self.id,
            "mimetype": "application/pdf",
        })

    def _cc_textile_order_now_whatsapp_amount(self):
        self.ensure_one()
        return "{:,.2f}".format(self.amount_total)

    def _cc_textile_order_now_whatsapp_item_count(self):
        self.ensure_one()
        return str(len(self.order_line.filtered(lambda line: not line.display_type)))

    # ------------------------------------------------------------------
    # Flow hooks
    # ------------------------------------------------------------------
    def _cc_textile_mark_order_now_pending(self, source="website"):
        res = super()._cc_textile_mark_order_now_pending(source=source)
        for order in self:
            order._cc_textile_order_now_whatsapp(
                "order_now_pending",
                values={
                    "amount": order._cc_textile_order_now_whatsapp_amount(),
                    "items": order._cc_textile_order_now_whatsapp_item_count(),
                },
                with_pdf=True,
            )
        return res

    def action_cc_textile_approve_order_now(self):
        res = super().action_cc_textile_approve_order_now()
        for order in self:
            order._cc_textile_order_now_whatsapp(
                "order_now_approved",
                values={"amount": order._cc_textile_order_now_whatsapp_amount()},
                with_pdf=True,
            )
        return res

    def _cc_textile_reject_order_now(self, reason=False, note=False, send_email=False):
        res = super()._cc_textile_reject_order_now(
            reason=reason, note=note, send_email=send_email,
        )
        for order in self:
            if reason:
                order._cc_textile_order_now_whatsapp(
                    "order_now_rejected",
                    values={"reason": reason.display_name},
                )
            else:
                order._cc_textile_order_now_whatsapp("order_now_rejected_no_reason")
        return res
