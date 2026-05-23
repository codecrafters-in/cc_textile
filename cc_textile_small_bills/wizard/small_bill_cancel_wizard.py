from odoo import _, fields, models


class CcTextileSmallBillCancelWizard(models.TransientModel):
    _name = "cc.textile.small.bill.cancel.wizard"
    _description = "Cancel Small Bill Confirmation"

    small_bill_id = fields.Many2one("cc.textile.small.bill", required=True, readonly=True)
    sale_order_id = fields.Many2one(related="small_bill_id.sale_order_id", readonly=True)
    total_amount = fields.Monetary(related="small_bill_id.total_amount", readonly=True)
    currency_id = fields.Many2one(related="small_bill_id.currency_id", readonly=True)
    reason = fields.Char()

    def action_confirm(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if self.reason:
            self.small_bill_id.message_post(body=_("Small bill cancelled: %(reason)s", reason=self.reason))
        self.small_bill_id._action_cancel_confirmed()
        return {"type": "ir.actions.act_window_close"}


class CcTextileSmallBillPaymentCancelWizard(models.TransientModel):
    _name = "cc.textile.small.bill.payment.cancel.wizard"
    _description = "Cancel Small-Bill Payment Confirmation"

    payment_id = fields.Many2one("cc.textile.small.bill.payment", required=True, readonly=True)
    small_bill_id = fields.Many2one(related="payment_id.small_bill_id", readonly=True)
    amount = fields.Monetary(related="payment_id.amount", readonly=True)
    currency_id = fields.Many2one(related="payment_id.currency_id", readonly=True)
    reason = fields.Char()

    def action_confirm(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if self.reason:
            self.small_bill_id.message_post(body=_("Small-bill payment cancelled: %(reason)s", reason=self.reason))
        self.payment_id._action_cancel_confirmed()
        return {"type": "ir.actions.act_window_close"}


class CcTextileSmallInvoicePaymentCancelWizard(models.TransientModel):
    _name = "cc.textile.small.invoice.payment.cancel.wizard"
    _description = "Cancel Small Invoice Payment Confirmation"

    payment_id = fields.Many2one("cc.textile.small.invoice.payment", required=True, readonly=True)
    small_invoice_id = fields.Many2one(related="payment_id.small_invoice_id", readonly=True)
    amount = fields.Monetary(related="payment_id.amount", readonly=True)
    currency_id = fields.Many2one(related="payment_id.currency_id", readonly=True)
    reason = fields.Char()

    def action_confirm(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if self.reason:
            self.small_invoice_id.message_post(body=_("Small invoice payment cancelled: %(reason)s", reason=self.reason))
        self.payment_id._action_cancel_confirmed()
        return {"type": "ir.actions.act_window_close"}
