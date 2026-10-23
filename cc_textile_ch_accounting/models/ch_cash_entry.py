from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

CATEGORIES = [
    ("expense", "Cash Expense"),
    ("income", "Other Cash Income"),
    ("withdrawal", "Owner Withdrawal (Drawings)"),
    ("deposit", "Capital Introduced"),
    ("to_ch_bank", "Cash to CH Bank / UPI"),
    ("from_ch_bank", "CH Bank / UPI to Cash"),
    ("to_wt", "Cash moved to WT books"),
    ("from_wt", "Cash received from WT books"),
]
# category -> (direction of the cash line, company field of the counterpart account)
CATEGORY_RULES = {
    "expense": ("out", "cc_ch_cash_expense_account_id"),
    "income": ("in", "cc_ch_other_income_account_id"),
    "withdrawal": ("out", "cc_ch_drawings_account_id"),
    "deposit": ("in", "cc_ch_capital_account_id"),
    "to_ch_bank": ("out", "cc_ch_bank_account_id"),
    "from_ch_bank": ("in", "cc_ch_bank_account_id"),
    "to_wt": ("out", "cc_ch_clearing_account_id"),
    "from_wt": ("in", "cc_ch_clearing_account_id"),
}


class CcTextileChCashEntry(models.Model):
    """Cash in / out of the CH cash book that is not a bill receipt or payment:
    expenses, other income, drawings, capital and transfers."""

    _name = "cc.textile.ch.cash.entry"
    _description = "CH Cash Entry"
    _inherit = ["mail.thread"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(default="/", copy=False, readonly=True)
    date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, readonly=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    category = fields.Selection(CATEGORIES, required=True, default="expense", tracking=True)
    direction = fields.Selection([("in", "Cash In"), ("out", "Cash Out")], compute="_compute_direction", store=True, precompute=True)
    journal_id = fields.Many2one(
        "account.journal",
        string="Cash Book",
        required=True,
        domain="[('cc_textile_is_kachha', '=', True), ('type', 'in', ('cash', 'bank')), ('company_id', '=', company_id)]",
        check_company=True,
        default=lambda self: self.env.company._cc_ch_books().cc_ch_cash_journal_id,
    )
    account_id = fields.Many2one(
        "account.account",
        string="Expense / Income Head",
        compute="_compute_account_id",
        store=True,
        precompute=True,
        readonly=False,
        required=True,
    )
    partner_id = fields.Many2one("res.partner", string="Paid to / Received from")
    amount = fields.Monetary(required=True, currency_field="currency_id", tracking=True)
    note = fields.Char(string="Narration")
    state = fields.Selection(
        [("draft", "Draft"), ("posted", "Posted"), ("cancelled", "Cancelled")],
        default="draft", required=True, tracking=True, copy=False,
    )
    move_id = fields.Many2one("account.move", string="CH Entry", readonly=True, copy=False)

    @api.depends("category")
    def _compute_direction(self):
        for entry in self:
            entry.direction = CATEGORY_RULES[entry.category][0] if entry.category else "out"

    @api.depends("category", "company_id")
    def _compute_account_id(self):
        for entry in self:
            if entry.category:
                books = entry.company_id._cc_ch_books()
                entry.account_id = books[CATEGORY_RULES[entry.category][1]]

    @api.model_create_multi
    def create(self, vals_list):
        entries = super().create(vals_list)
        for entry in entries.filtered(lambda e: e.name in (False, "/")):
            entry.name = self.env["ir.sequence"].sudo().with_company(entry.company_id).next_by_code(
                "cc.textile.ch.cash.entry"
            ) or "/"
        return entries

    def action_post(self):
        engine = self.env["cc.textile.ch.sync"]
        for entry in self:
            if entry.state != "draft":
                raise UserError(_("Only draft cash entries can be posted."))
            if float_compare(entry.amount, 0.0, precision_rounding=entry.currency_id.rounding) <= 0:
                raise UserError(_("The amount must be greater than zero."))
            cash_account = entry.journal_id.default_account_id
            if entry.account_id == cash_account:
                raise UserError(_("Choose a counterpart different from the cash book's own account."))
            label = entry.note or dict(CATEGORIES)[entry.category]
            partner = entry.partner_id.commercial_partner_id or None
            cash = {"account": cash_account, "partner": partner, "name": label}
            other = {"account": entry.account_id, "partner": partner, "name": label}
            if entry.direction == "in":
                lines = [{**cash, "debit": entry.amount}, {**other, "credit": entry.amount}]
            else:
                lines = [{**other, "debit": entry.amount}, {**cash, "credit": entry.amount}]
            move = engine._cc_ch_upsert_move(
                entry.move_id, entry.company_id, entry.journal_id, entry.date,
                f"{entry.name} - {label}", lines, {"cc_ch_cash_entry_id": entry.id},
            )
            entry.write({"move_id": move.id, "state": "posted"})
        return True

    def action_cancel(self):
        engine = self.env["cc.textile.ch.sync"]
        for entry in self:
            if entry.move_id:
                engine._cc_ch_cancel_move(entry.move_id)
        self.write({"state": "cancelled"})
        return True

    def action_draft(self):
        self.filtered(lambda e: e.state == "cancelled").write({"state": "draft", "move_id": False})
        return True

    def unlink(self):
        if any(entry.state == "posted" for entry in self):
            raise UserError(_("Cancel a posted cash entry instead of deleting it."))
        return super().unlink()

    def action_view_move(self):
        self.ensure_one()
        return self.move_id._get_records_action() if self.move_id else False
