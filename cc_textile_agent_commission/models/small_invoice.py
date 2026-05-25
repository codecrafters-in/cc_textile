from odoo import models


class CcTextileSmallInvoice(models.Model):
    _inherit = "cc.textile.small.invoice"

    def _cc_textile_sync_agent_commissions(self):
        self.env["cc.textile.agent.commission.line"]._sync_from_small_invoices(self)
        return True

    def _sync_state_from_payments(self):
        result = super()._sync_state_from_payments()
        self._cc_textile_sync_agent_commissions()
        return result
