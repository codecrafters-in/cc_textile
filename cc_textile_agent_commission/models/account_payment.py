from odoo import api, models


class AccountPayment(models.Model):
    _inherit = "account.payment"

    def _cc_textile_commission_invoices(self):
        # Payments without a journal entry drive payment_state directly through
        # matched_payment_ids and never create partial reconciles.
        return self.filtered(lambda payment: not payment.move_id).invoice_ids.filtered(
            lambda move: move.move_type == "out_invoice"
        )

    @api.model_create_multi
    def create(self, vals_list):
        payments = super().create(vals_list)
        invoices = payments._cc_textile_commission_invoices()
        if invoices:
            self.env["cc.textile.agent.commission.line"]._sync_from_account_moves(invoices)
        return payments

    def write(self, vals):
        tracked = {"state", "amount", "invoice_ids", "date"}
        invoices_before = self.env["account.move"]
        if tracked.intersection(vals):
            invoices_before = self._cc_textile_commission_invoices()
        result = super().write(vals)
        if tracked.intersection(vals):
            invoices = invoices_before | self._cc_textile_commission_invoices()
            if invoices:
                self.env["cc.textile.agent.commission.line"]._sync_from_account_moves(invoices)
        return result
