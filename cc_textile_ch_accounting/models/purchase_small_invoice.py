from odoo import api, fields, models


class CcTextilePurchaseSmallInvoice(models.Model):
    _name = "cc.textile.purchase.small.invoice"
    _inherit = ["cc.textile.purchase.small.invoice", "cc.textile.ch.bill.mixin"]

    _cc_ch_side = "supplier"
    _cc_ch_bill_field = "cc_ch_purchase_small_invoice_id"

    @api.model_create_multi
    def create(self, vals_list):
        invoices = super().create(vals_list)
        invoices._cc_ch_sync_move()
        return invoices

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get("cc_ch_sync") and {"state", "invoice_date", "account_move_id"}.intersection(vals):
            self._cc_ch_sync_move()
        return result

    def action_cc_ch_receive_payment(self):
        return self.env["cc.textile.ch.receipt"]._cc_ch_action_from_bills(self)

    def action_cc_ch_view_move(self):
        self.ensure_one()
        return self.cc_ch_move_id._get_records_action() if self.cc_ch_move_id else False


class CcTextilePurchaseSmallInvoicePayment(models.Model):
    _name = "cc.textile.purchase.small.invoice.payment"
    _inherit = ["cc.textile.purchase.small.invoice.payment", "cc.textile.ch.payment.mixin"]

    _cc_ch_side = "supplier"
    _cc_ch_bill_field = "cc_ch_purchase_small_invoice_id"
    _cc_ch_payment_field = "cc_ch_purchase_payment_id"

    @api.model_create_multi
    def create(self, vals_list):
        payments = super().create(vals_list)
        if not self.env.context.get("cc_ch_from_receipt"):
            payments._cc_ch_sync_move()
        return payments

    def write(self, vals):
        self._cc_ch_check_receipt_owned(vals)
        result = super().write(vals)
        if (
            not self.env.context.get("cc_ch_sync")
            and not self.env.context.get("cc_ch_from_receipt")
            and {"amount", "state", "date", "method", "deduction_ids"}.intersection(vals)
        ):
            self._cc_ch_sync_move()
        return result

    def _action_cancel_confirmed(self):
        self._cc_ch_check_receipt_owned()
        return super()._action_cancel_confirmed()


class CcTextilePurchaseSmallInvoicePaymentDeduction(models.Model):
    _inherit = "cc.textile.purchase.small.invoice.payment.deduction"

    @api.model_create_multi
    def create(self, vals_list):
        deductions = super().create(vals_list)
        deductions._cc_ch_resync_payments()
        return deductions

    def write(self, vals):
        self.payment_id._cc_ch_check_receipt_owned()
        result = super().write(vals)
        self._cc_ch_resync_payments()
        return result

    def unlink(self):
        self.payment_id._cc_ch_check_receipt_owned()
        payments = self.payment_id
        result = super().unlink()
        if not self.env.context.get("cc_ch_from_receipt"):
            payments.exists()._cc_ch_sync_move()
        return result

    def _cc_ch_resync_payments(self):
        if self.env.context.get("cc_ch_from_receipt"):
            return
        payments = self.payment_id.sudo().filtered("cc_ch_move_id")
        payments._cc_ch_sync_move()
