from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero


class CcTextileChOpening(models.Model):
    """Opening balances of the CH books: party dues bill by bill, cash in hand and
    any other CH balance, posted as one entry against CH Opening Balance."""

    _name = "cc.textile.ch.opening"
    _description = "CH Opening Balances"
    _inherit = ["mail.thread"]
    _order = "date desc, id desc"

    name = fields.Char(default="/", copy=False, readonly=True)
    date = fields.Date(
        required=True,
        default=lambda self: fields.Date.to_date("%s-04-01" % (
            fields.Date.context_today(self).year - (1 if fields.Date.context_today(self).month < 4 else 0)
        )),
        tracking=True,
        help="Opening entries are dated the first day of the period (WT openings use 1 April).",
    )
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, readonly=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    note = fields.Text()
    line_ids = fields.One2many("cc.textile.ch.opening.line", "opening_id", string="Balances", copy=True)
    state = fields.Selection(
        [("draft", "Draft"), ("posted", "Posted"), ("cancelled", "Cancelled")],
        default="draft", required=True, tracking=True, copy=False,
    )
    move_id = fields.Many2one("account.move", string="CH Entry", readonly=True, copy=False)
    receivable_total = fields.Monetary(compute="_compute_totals", currency_field="currency_id", string="Customer Dues")
    payable_total = fields.Monetary(compute="_compute_totals", currency_field="currency_id", string="Vendor Dues")
    cash_total = fields.Monetary(compute="_compute_totals", currency_field="currency_id", string="Cash in Hand")

    @api.depends("line_ids.amount", "line_ids.kind")
    def _compute_totals(self):
        for opening in self:
            lines = opening.line_ids
            opening.receivable_total = sum(lines.filtered(lambda l: l.kind == "receivable").mapped("amount"))
            opening.payable_total = sum(lines.filtered(lambda l: l.kind == "payable").mapped("amount"))
            opening.cash_total = sum(lines.filtered(lambda l: l.kind == "cash").mapped("amount"))

    @api.model_create_multi
    def create(self, vals_list):
        openings = super().create(vals_list)
        for opening in openings.filtered(lambda o: o.name in (False, "/")):
            opening.name = self.env["ir.sequence"].sudo().with_company(opening.company_id).next_by_code(
                "cc.textile.ch.opening"
            ) or "/"
        return openings

    def _cc_ch_move_lines(self, books):
        self.ensure_one()
        opening_account = books.cc_ch_opening_account_id
        lines = []
        for line in self.line_ids:
            label = line.bill_ref or _("Opening %s", self.name)
            if line.kind == "receivable":
                lines.append({"account": books.cc_ch_receivable_account_id, "partner": line.partner_id.commercial_partner_id,
                              "debit": line.amount, "name": label, "date_maturity": line.bill_date or self.date})
            elif line.kind == "payable":
                lines.append({"account": books.cc_ch_payable_account_id, "partner": line.partner_id.commercial_partner_id,
                              "credit": line.amount, "name": label, "date_maturity": line.bill_date or self.date})
            elif line.kind == "cash":
                lines.append({"account": line.account_id or books.cc_ch_cash_account_id, "debit": line.amount, "name": label})
            else:
                key = "debit" if line.direction == "debit" else "credit"
                lines.append({"account": line.account_id, "partner": line.partner_id.commercial_partner_id or None,
                              key: line.amount, "name": label})
        balance = sum(l.get("debit", 0.0) - l.get("credit", 0.0) for l in lines)
        if not float_is_zero(balance, precision_rounding=self.currency_id.rounding):
            lines.append({
                "account": opening_account,
                "credit" if balance > 0 else "debit": abs(balance),
                "name": _("CH opening balance %s", self.name),
            })
        return lines

    def action_post(self):
        engine = self.env["cc.textile.ch.sync"]
        for opening in self:
            if opening.state != "draft":
                raise UserError(_("Only draft openings can be posted."))
            if not opening.line_ids:
                raise UserError(_("Add at least one opening balance."))
            books = opening.company_id._cc_ch_books()
            move = engine._cc_ch_upsert_move(
                opening.move_id, opening.company_id, books.cc_ch_misc_journal_id, opening.date,
                _("CH Opening %s", opening.name), opening._cc_ch_move_lines(books),
                {"cc_ch_opening_id": opening.id},
            )
            opening.write({"move_id": move.id, "state": "posted"})
        return True

    def action_draft(self):
        """Correct a posted opening: its entry goes back to draft — refused while a
        receipt has already been matched against one of its dues."""
        engine = self.env["cc.textile.ch.sync"]
        for opening in self:
            move = opening.move_id.sudo()
            if move and move.line_ids.filtered(lambda l: l.matched_debit_ids or l.matched_credit_ids):
                raise UserError(_("Some dues of %s are already settled by receipts; cancel those receipts first.", opening.name))
            if move:
                engine._cc_ch_cancel_move(move)
            opening.write({"state": "draft", "move_id": False})
        return True

    def action_cancel(self):
        self.action_draft()
        self.write({"state": "cancelled"})
        return True

    def unlink(self):
        if any(opening.state == "posted" for opening in self):
            raise UserError(_("Reset the opening to draft before deleting it."))
        return super().unlink()

    def action_view_move(self):
        self.ensure_one()
        return self.move_id._get_records_action() if self.move_id else False


class CcTextileChOpeningLine(models.Model):
    _name = "cc.textile.ch.opening.line"
    _description = "CH Opening Balance Line"
    _order = "opening_id, kind, bill_date, id"

    opening_id = fields.Many2one("cc.textile.ch.opening", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="opening_id.company_id", store=True, readonly=True, index=True)
    currency_id = fields.Many2one(related="opening_id.currency_id")
    kind = fields.Selection(
        [
            ("receivable", "Customer CH Due"),
            ("payable", "Vendor CH Due"),
            ("cash", "Cash in Hand"),
            ("other", "Other CH Balance"),
        ],
        string="Type",
        required=True,
        default="receivable",
    )
    partner_id = fields.Many2one("res.partner", string="Party")
    bill_ref = fields.Char(string="Old Bill No.")
    bill_date = fields.Date(string="Bill Date")
    account_id = fields.Many2one(
        "account.account",
        domain="[('cc_textile_is_kachha', '=', True)]",
        help="Only for cash (optional) and other balances.",
    )
    direction = fields.Selection([("debit", "Debit"), ("credit", "Credit")], default="debit")
    amount = fields.Monetary(required=True, currency_field="currency_id")

    @api.constrains("kind", "partner_id", "account_id", "amount")
    def _check_line(self):
        for line in self:
            if float_compare(line.amount, 0.0, precision_rounding=line.currency_id.rounding or 0.01) <= 0:
                raise ValidationError(_("Opening amounts must be greater than zero."))
            if line.kind in ("receivable", "payable") and not line.partner_id:
                raise ValidationError(_("Customer and vendor dues need a party."))
            if line.kind == "other" and not line.account_id:
                raise ValidationError(_("Other balances need a CH account."))
