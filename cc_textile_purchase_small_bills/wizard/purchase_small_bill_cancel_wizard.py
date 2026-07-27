from odoo import _, fields, models


class CcTextilePurchaseSmallBillCancelWizard(models.TransientModel):
    _name = "cc.textile.purchase.small.bill.cancel.wizard"
    _description = "Cancel Purchase Small Bill Confirmation"

    small_bill_id = fields.Many2one("cc.textile.purchase.small.bill", required=True, readonly=True)
    purchase_order_id = fields.Many2one(related="small_bill_id.purchase_order_id", readonly=True)
    total_amount = fields.Monetary(related="small_bill_id.total_amount", readonly=True)
    currency_id = fields.Many2one(related="small_bill_id.currency_id", readonly=True)
    reason = fields.Char()

    def action_confirm(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if self.reason:
            self.small_bill_id.message_post(body=_("Purchase small bill cancelled: %(reason)s", reason=self.reason))
        self.small_bill_id._action_cancel_confirmed()
        return {"type": "ir.actions.act_window_close"}


class CcTextilePurchaseSmallInvoicePaymentCancelWizard(models.TransientModel):
    _name = "cc.textile.purchase.small.invoice.payment.cancel.wizard"
    _description = "Cancel Purchase Small Bill Payment Confirmation"

    payment_id = fields.Many2one("cc.textile.purchase.small.invoice.payment", required=True, readonly=True)
    small_invoice_id = fields.Many2one(related="payment_id.small_invoice_id", readonly=True)
    amount = fields.Monetary(related="payment_id.amount", readonly=True)
    currency_id = fields.Many2one(related="payment_id.currency_id", readonly=True)
    reason = fields.Char()

    def action_confirm(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if self.reason:
            self.small_invoice_id.message_post(
                body=_("Purchase small bill payment cancelled: %(reason)s", reason=self.reason)
            )
        self.payment_id._action_cancel_confirmed()
        return {"type": "ir.actions.act_window_close"}
