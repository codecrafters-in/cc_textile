from odoo import api, models


class AccountPartialReconcile(models.Model):
    _inherit = "account.partial.reconcile"

    def _cc_textile_commission_moves(self):
        return (self.debit_move_id | self.credit_move_id).move_id.filtered(
            lambda move: move.move_type == "out_invoice"
        )

    @api.model_create_multi
    def create(self, vals_list):
        partials = super().create(vals_list)
        moves = partials._cc_textile_commission_moves()
        if moves:
            self.env["cc.textile.agent.commission.line"]._sync_from_account_moves(moves)
        return partials

    def unlink(self):
        move_ids = self._cc_textile_commission_moves().ids
        result = super().unlink()
        moves = self.env["account.move"].browse(move_ids).exists()
        if moves:
            self.env["cc.textile.agent.commission.line"]._sync_from_account_moves(moves)
        return result
