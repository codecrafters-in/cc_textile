from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    cc_textile_commission_line_ids = fields.One2many(
        "cc.textile.agent.commission.line",
        "account_move_id",
        string="Agent Commission Lines",
    )
    cc_textile_commission_expected = fields.Monetary(
        compute="_compute_cc_textile_commission_amounts",
        string="Expected Agent Commission",
    )
    cc_textile_commission_payable = fields.Monetary(
        compute="_compute_cc_textile_commission_amounts",
        string="Payable Agent Commission",
    )
    cc_textile_commission_line_count = fields.Integer(compute="_compute_cc_textile_commission_amounts")

    @api.depends(
        "cc_textile_commission_line_ids.commission_amount",
        "cc_textile_commission_line_ids.commission_payable",
    )
    def _compute_cc_textile_commission_amounts(self):
        for move in self:
            lines = move.sudo().cc_textile_commission_line_ids
            move.cc_textile_commission_expected = sum(lines.mapped("commission_amount"))
            move.cc_textile_commission_payable = sum(lines.mapped("commission_payable"))
            move.cc_textile_commission_line_count = len(lines)

    def _cc_textile_sync_agent_commissions(self):
        invoices = self.filtered(lambda move: move.move_type == "out_invoice")
        if invoices:
            self.env["cc.textile.agent.commission.line"]._sync_from_account_moves(invoices)

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        posted._cc_textile_sync_agent_commissions()
        return posted

    def button_draft(self):
        result = super().button_draft()
        self._cc_textile_sync_agent_commissions()
        return result

    def button_cancel(self):
        result = super().button_cancel()
        self._cc_textile_sync_agent_commissions()
        return result

    def _invoice_paid_hook(self):
        result = super()._invoice_paid_hook()
        self._cc_textile_sync_agent_commissions()
        return result

    def action_view_cc_textile_commission_lines(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_agent_commission.action_agent_commission_lines")
        action["domain"] = [("account_move_id", "=", self.id)]
        action["context"] = {}
        return action
