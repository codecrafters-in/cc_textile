from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    cc_textile_is_kachha = fields.Boolean(
        related="journal_id.cc_textile_is_kachha",
        store=True,
        index=True,
        string="Kachha (CH)",
    )
    cc_ch_small_invoice_id = fields.Many2one(
        "cc.textile.small.invoice",
        string="CH Sales Bill",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )
    cc_ch_purchase_small_invoice_id = fields.Many2one(
        "cc.textile.purchase.small.invoice",
        string="CH Purchase Bill",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )
    cc_ch_payment_id = fields.Many2one(
        "cc.textile.small.invoice.payment",
        string="CH Receipt (single bill)",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )
    cc_ch_purchase_payment_id = fields.Many2one(
        "cc.textile.purchase.small.invoice.payment",
        string="CH Vendor Payment (single bill)",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )
    cc_ch_receipt_id = fields.Many2one(
        "cc.textile.ch.receipt",
        string="CH Receipt / Payment",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )
    cc_ch_cash_entry_id = fields.Many2one(
        "cc.textile.ch.cash.entry",
        string="CH Cash Entry",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )
    cc_ch_opening_id = fields.Many2one(
        "cc.textile.ch.opening",
        string="CH Opening",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )
    cc_ch_commission_payout_id = fields.Many2one(
        "cc.textile.agent.commission.payout",
        string="Commission Payout",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )
    cc_ch_commission_payment_id = fields.Many2one(
        "cc.textile.agent.commission.payout.payment",
        string="Commission Payment",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
    )

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        # Runs after the small-bill modules have snapshotted their CH bills in
        # their own _post / _create_invoices, so the bills exist by now.
        sale_moves = posted.filtered(lambda move: move.move_type == "out_invoice")
        purchase_moves = posted.filtered(lambda move: move.move_type == "in_invoice")
        if sale_moves:
            sale_moves.sudo().cc_textile_small_invoice_ids._cc_ch_sync_move()
        if purchase_moves:
            purchase_moves.sudo().cc_textile_purchase_small_invoice_ids._cc_ch_sync_move()
        return posted

    def button_draft(self):
        self._cc_ch_check_document_owned()
        return super().button_draft()

    def button_cancel(self):
        self._cc_ch_check_document_owned()
        return super().button_cancel()

    def _cc_ch_check_document_owned(self):
        """A CH entry follows its CH document; changing it by hand would put the
        books and the CH bill/receipt out of step."""
        if self.env.context.get("cc_ch_sync"):
            return
        for move in self.sudo().filtered("cc_textile_is_kachha"):
            if (
                move.cc_ch_small_invoice_id
                or move.cc_ch_purchase_small_invoice_id
                or move.cc_ch_payment_id
                or move.cc_ch_purchase_payment_id
                or move.cc_ch_receipt_id
                or move.cc_ch_cash_entry_id
                or move.cc_ch_opening_id
                or move.cc_ch_commission_payout_id
                or move.cc_ch_commission_payment_id
            ):
                raise UserError(_(
                    "%(move)s is generated from a CH document. Change or cancel the CH document instead.",
                    move=move.display_name,
                ))


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    cc_textile_is_kachha = fields.Boolean(
        related="journal_id.cc_textile_is_kachha",
        store=True,
        index=True,
        string="Kachha (CH)",
    )
    cc_ch_small_invoice_id = fields.Many2one(
        "cc.textile.small.invoice",
        string="CH Sales Bill",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
        help="CH bill this CH Debtors item belongs to; used to match receipts to bills.",
    )
    cc_ch_purchase_small_invoice_id = fields.Many2one(
        "cc.textile.purchase.small.invoice",
        string="CH Purchase Bill",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
        help="CH bill this CH Creditors item belongs to; used to match payments to bills.",
    )
    cc_ch_commission_payout_id = fields.Many2one(
        "cc.textile.agent.commission.payout",
        string="Commission Payout",
        copy=False,
        index="btree_not_null",
        ondelete="set null",
        groups="cc_textile_ch_accounting.group_ch_accounts",
        help="Commission payout this CH Creditors item belongs to; used to match payments to it.",
    )
    cc_ch_is_advance = fields.Boolean(
        string="CH Advance",
        copy=False,
        groups="cc_textile_ch_accounting.group_ch_accounts",
        help="Advance kept on a CH receipt / payment, or the adjustment of one against bills.",
    )

    @api.model
    def _cc_ch_open_lines_domain(self, partner, side, company=None):
        """Open CH debtor (side='customer') / creditor (side='supplier') items of a partner."""
        company = company or self.env.company
        books = company._cc_ch_books()
        account = books.cc_ch_receivable_account_id if side == "customer" else books.cc_ch_payable_account_id
        return [
            ("company_id", "=", company.id),
            ("account_id", "=", account.id),
            ("partner_id", "=", partner.commercial_partner_id.id),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
            ("amount_residual", "!=", 0.0),
        ]
