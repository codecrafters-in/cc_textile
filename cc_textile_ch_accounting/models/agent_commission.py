"""Agent commission in the CH books, the standard vendor-bill way:

* confirming a payout is the agent's bill:   Dr CH Agent Commission / Cr CH Creditors (agent)
* each payout payment is the vendor payment: Dr CH Creditors (agent) / Cr CH Cash or CH Bank

The payout's CH Creditors item and its payments are matched like a bill and its
payments, so unpaid commission shows as payable to the agent in the CH party
ledger, and paid commission shows in the CH cash book and the P&L.
"""
from odoo import api, fields, models
from odoo.tools import float_is_zero

CH_GROUP = "cc_textile_ch_accounting.group_ch_accounts"
PAYOUT_FIELD = "cc_ch_commission_payout_id"


class AgentCommissionPayout(models.Model):
    _inherit = "cc.textile.agent.commission.payout"

    cc_ch_move_id = fields.Many2one(
        "account.move", string="CH Entry", copy=False, readonly=True, groups=CH_GROUP
    )

    def _cc_ch_should_book(self):
        self.ensure_one()
        books = self.company_id._cc_ch_root()
        return (
            books.cc_ch_book_commission
            and self.state in ("confirmed", "partial", "paid")
            and not float_is_zero(self.total_amount, precision_rounding=self.currency_id.rounding)
        )

    def _cc_ch_sync_move(self):
        engine = self.env["cc.textile.ch.sync"]
        for payout in self.sudo():
            move = payout.cc_ch_move_id
            if not payout._cc_ch_should_book():
                if move and move.state != "cancel":
                    engine._cc_ch_cancel_move(move)
                continue
            books = payout.company_id._cc_ch_books()
            agent = payout.agent_id.partner_id.commercial_partner_id
            label = f"{payout.name} - {payout.agent_id.name}"
            lines = [
                {"account": books.cc_ch_commission_account_id, "partner": agent,
                 "debit": payout.total_amount, "name": label},
                {"account": books.cc_ch_payable_account_id, "partner": agent,
                 "credit": payout.total_amount, "name": label, "date_maturity": payout.date,
                 PAYOUT_FIELD: payout.id},
            ]
            move = engine._cc_ch_upsert_move(
                move, payout.company_id, books.cc_ch_purchase_journal_id, payout.date, label, lines,
                {"cc_ch_commission_payout_id": payout.id},
            )
            if move != payout.cc_ch_move_id:
                payout.cc_ch_move_id = move
            engine._cc_ch_reconcile_bills(payout, books.cc_ch_payable_account_id, PAYOUT_FIELD)
        return True

    def action_cc_ch_view_moves(self):
        self.ensure_one()
        moves = self.cc_ch_move_id | self.payment_ids.cc_ch_move_id
        action = self.env["ir.actions.act_window"]._for_xml_id("account.action_move_journal_line")
        action.update({"domain": [("id", "in", moves.ids)], "context": {}, "name": self.name})
        return action

    def action_confirm(self):
        result = super().action_confirm()
        self._cc_ch_sync_move()
        return result

    def action_cancel(self):
        result = super().action_cancel()
        self._cc_ch_sync_move()
        return result

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get("cc_ch_sync") and {"state", "date"}.intersection(vals):
            self.filtered("cc_ch_move_id")._cc_ch_sync_move()
        return result


class AgentCommissionPayoutPayment(models.Model):
    _inherit = "cc.textile.agent.commission.payout.payment"

    cc_ch_move_id = fields.Many2one(
        "account.move", string="CH Entry", copy=False, readonly=True, groups=CH_GROUP
    )

    def _cc_ch_sync_move(self):
        engine = self.env["cc.textile.ch.sync"]
        for payment in self.sudo():
            payout = payment.payout_id
            move = payment.cc_ch_move_id
            if payment.state != "active" or not payout._cc_ch_should_book():
                if move and move.state != "cancel":
                    engine._cc_ch_cancel_move(move)
                continue
            books = payout.company_id._cc_ch_books()
            journal = payout.company_id._cc_ch_journal_for_method(payment.method)
            agent = payout.agent_id.partner_id.commercial_partner_id
            label = f"{payout.name} - {payout.agent_id.name}" + (f" ({payment.reference})" if payment.reference else "")
            lines = [
                {"account": books.cc_ch_payable_account_id, "partner": agent,
                 "debit": payment.amount, "name": label, PAYOUT_FIELD: payout.id},
                {"account": journal.default_account_id, "partner": agent,
                 "credit": payment.amount, "name": label},
            ]
            move = engine._cc_ch_upsert_move(
                move, payout.company_id, journal, payment.date, label, lines,
                {"cc_ch_commission_payment_id": payment.id},
            )
            if move != payment.cc_ch_move_id:
                payment.with_context(cc_textile_cancel_payout=True).cc_ch_move_id = move
            engine._cc_ch_reconcile_bills(payout, books.cc_ch_payable_account_id, PAYOUT_FIELD)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        payments = super().create(vals_list)
        payments._cc_ch_sync_move()
        return payments

    def write(self, vals):
        result = super().write(vals)
        if not self.env.context.get("cc_ch_sync") and {"amount", "date", "method", "state", "reference"}.intersection(vals):
            self._cc_ch_sync_move()
        return result
