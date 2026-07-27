from odoo import api, models


class CcTextileSmallInvoice(models.Model):
    _inherit = "cc.textile.small.invoice"

    def _cc_textile_sync_agent_commissions(self):
        self.env["cc.textile.agent.commission.line"]._sync_from_small_invoices(self)
        return True

    def _sync_state_from_payments(self):
        result = super()._sync_state_from_payments()
        self._cc_textile_sync_agent_commissions()
        return result

    @api.model_create_multi
    def create(self, vals_list):
        invoices = super().create(vals_list)
        # Standalone cash bills (full cash orders) earn commission the moment
        # they are issued — move-backed small invoices keep earning it through
        # the invoice posting flow instead.
        standalone = invoices.filtered(lambda invoice: not invoice.account_move_id)
        if standalone:
            standalone._cc_textile_sync_agent_commissions()
        return invoices

    def write(self, vals):
        result = super().write(vals)
        if "state" in vals:
            standalone = self.filtered(lambda invoice: not invoice.account_move_id)
            if standalone:
                standalone._cc_textile_sync_agent_commissions()
        return result
