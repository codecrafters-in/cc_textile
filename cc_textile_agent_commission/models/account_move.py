from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _invoice_paid_hook(self):
        result = super()._invoice_paid_hook()
        self.env["cc.textile.agent.commission.line"]._sync_from_account_moves(self)
        return result
