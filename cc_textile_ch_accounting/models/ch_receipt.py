from collections import defaultdict

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero, float_round

METHODS = [("cash", "Cash"), ("upi", "UPI"), ("bank", "Bank"), ("other", "Other")]

SIDES = {
    "customer": {
        "bill_model": "cc.textile.small.invoice",
        "payment_model": "cc.textile.small.invoice.payment",
        "bill_field": "cc_ch_small_invoice_id",
        "sequence": "cc.textile.ch.receipt.customer",
        "manager_group": "sales_team.group_sale_manager",
    },
    "supplier": {
        "bill_model": "cc.textile.purchase.small.invoice",
        "payment_model": "cc.textile.purchase.small.invoice.payment",
        "bill_field": "cc_ch_purchase_small_invoice_id",
        "sequence": "cc.textile.ch.receipt.supplier",
        "manager_group": "purchase.group_purchase_manager",
    },
}


class CcTextileChReceipt(models.Model):
    """One CH receipt (customer) or CH payment (vendor) settling any number of open
    CH bills and opening dues of one party, with vatav / kasar / discount… deductions."""

    _name = "cc.textile.ch.receipt"
    _description = "CH Receipt / Vendor Payment"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"
    _check_company_auto = True

    name = fields.Char(default="/", copy=False, readonly=True, index="trigram")
    partner_type = fields.Selection(
        [("customer", "Customer Receipt"), ("supplier", "Vendor Payment")],
        required=True,
        default="customer",
        readonly=True,
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Party",
        required=True,
        tracking=True,
        domain="[('parent_id', '=', False)]",
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, readonly=True
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    method = fields.Selection(METHODS, required=True, default="cash", tracking=True)
    journal_id = fields.Many2one(
        "account.journal",
        compute="_compute_journal_id",
        store=True,
        precompute=True,
        readonly=False,
        required=True,
        check_company=True,
        domain="[('cc_textile_is_kachha', '=', True), ('type', 'in', ('cash', 'bank'))]",
    )
    amount = fields.Monetary(string="Cash / Amount", currency_field="currency_id", tracking=True,
                             help="Money actually received / paid. May be 0 when the bills are "
                             "settled by deductions only.")
    reference = fields.Char()
    note = fields.Text()
    deduction_ids = fields.One2many("cc.textile.ch.receipt.deduction", "receipt_id", string="Deductions", copy=True)
    line_ids = fields.One2many("cc.textile.ch.receipt.line", "receipt_id", string="Bills", copy=False)
    deduction_total = fields.Monetary(compute="_compute_totals", store=True, currency_field="currency_id")
    settled_total = fields.Monetary(compute="_compute_totals", store=True, currency_field="currency_id",
                                    string="Total Settled", help="Cash / amount plus deductions.")
    allocated_total = fields.Monetary(compute="_compute_totals", store=True, currency_field="currency_id",
                                      string="Allocated to Bills")
    difference = fields.Monetary(compute="_compute_totals", store=True, currency_field="currency_id",
                                 string="Not Allocated")
    open_total = fields.Monetary(compute="_compute_open_total", currency_field="currency_id", string="Party Due")
    state = fields.Selection(
        [("draft", "Draft"), ("posted", "Posted"), ("cancelled", "Cancelled")],
        default="draft",
        required=True,
        tracking=True,
        copy=False,
    )
    move_id = fields.Many2one("account.move", string="CH Entry", readonly=True, copy=False)
    payment_ids = fields.One2many("cc.textile.small.invoice.payment", "cc_ch_receipt_id", string="Bill Receipts")
    purchase_payment_ids = fields.One2many(
        "cc.textile.purchase.small.invoice.payment", "cc_ch_receipt_id", string="Bill Payments"
    )

    @api.depends("method", "company_id")
    def _compute_journal_id(self):
        for receipt in self:
            receipt.journal_id = receipt.company_id._cc_ch_journal_for_method(receipt.method)

    @api.depends("amount", "deduction_ids.amount", "line_ids.allocated_amount", "line_ids.open_amount")
    def _compute_totals(self):
        for receipt in self:
            receipt.deduction_total = sum(receipt.deduction_ids.mapped("amount"))
            receipt.settled_total = receipt.amount + receipt.deduction_total
            receipt.allocated_total = sum(receipt.line_ids.mapped("allocated_amount"))
            receipt.difference = receipt.settled_total - receipt.allocated_total

    @api.depends("line_ids.open_amount")
    def _compute_open_total(self):
        for receipt in self:
            receipt.open_total = sum(receipt.line_ids.mapped("open_amount"))

    # ------------------------------------------------------------------
    # Bills
    # ------------------------------------------------------------------
    def _cc_ch_side(self):
        return SIDES[self.partner_type]

    def _cc_ch_open_lines(self):
        self.ensure_one()
        if not self.partner_id:
            return self.env["account.move.line"]
        domain = self.env["account.move.line"]._cc_ch_open_lines_domain(self.partner_id, self.partner_type, self.company_id)
        sign = 1 if self.partner_type == "customer" else -1
        lines = self.env["account.move.line"].sudo().search(domain, order="date_maturity, date, id")
        # Bills / openings only (debit for customers, credit for vendors); advances stay out.
        return lines.filtered(lambda line: sign * line.amount_residual > 0)

    def action_load_bills(self):
        for receipt in self:
            if receipt.state != "draft":
                raise UserError(_("Only draft receipts can be changed."))
            existing = receipt.line_ids.move_line_id
            new_lines = receipt._cc_ch_open_lines() - existing
            receipt.line_ids = [Command.create({"move_line_id": line.id}) for line in new_lines]
        return True

    def action_auto_allocate(self):
        """Allocate cash + deductions to the oldest bills first."""
        for receipt in self:
            if receipt.state != "draft":
                raise UserError(_("Only draft receipts can be changed."))
            if not receipt.line_ids:
                receipt.action_load_bills()
            remaining = receipt.settled_total
            rounding = receipt.currency_id.rounding
            for line in receipt.line_ids.sorted(lambda l: (l.due_date or l.bill_date or fields.Date.today(), l.bill_date or fields.Date.today(), l.id)):
                allocation = min(remaining, line.open_amount) if remaining > 0 else 0.0
                line.allocated_amount = float_round(allocation, precision_rounding=rounding)
                remaining -= line.allocated_amount
        return True

    @api.onchange("partner_id", "partner_type")
    def _onchange_partner_id(self):
        if self.state == "draft":
            self.line_ids = [Command.clear()] + [
                Command.create({"move_line_id": line.id}) for line in self._cc_ch_open_lines()
            ]

    # ------------------------------------------------------------------
    # Posting
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        receipts = super().create(vals_list)
        for receipt in receipts:
            if receipt.name in (False, "/"):
                receipt.name = self.env["ir.sequence"].sudo().with_company(receipt.company_id).next_by_code(
                    receipt._cc_ch_side()["sequence"]
                ) or "/"
        return receipts

    def _cc_ch_check_postable(self):
        self.ensure_one()
        rounding = self.currency_id.rounding
        if self.state != "draft":
            raise UserError(_("Only draft receipts can be posted."))
        if float_compare(self.amount, 0.0, precision_rounding=rounding) < 0:
            raise ValidationError(_("The amount cannot be negative."))
        if any(float_compare(d.amount, 0.0, precision_rounding=rounding) <= 0 for d in self.deduction_ids):
            raise ValidationError(_("Each deduction must be greater than zero."))
        lines = self.line_ids.filtered(lambda l: not float_is_zero(l.allocated_amount, precision_rounding=rounding))
        if not lines:
            raise UserError(_("Allocate the amount to at least one bill."))
        if float_compare(self.settled_total, 0.0, precision_rounding=rounding) <= 0:
            raise UserError(_("Enter an amount or at least one deduction."))
        if float_compare(self.allocated_total, self.settled_total, precision_rounding=rounding) != 0:
            raise UserError(_(
                "Cash plus deductions (%(settled).2f) must equal the amount allocated to bills (%(allocated).2f).",
                settled=self.settled_total, allocated=self.allocated_total,
            ))
        for line in lines:
            if float_compare(line.allocated_amount, 0.0, precision_rounding=rounding) < 0:
                raise ValidationError(_("Allocated amounts cannot be negative."))
            current_open = abs(line.move_line_id.sudo().amount_residual)
            if line.move_line_id.sudo().reconciled or float_compare(line.allocated_amount, current_open, precision_rounding=rounding) > 0:
                raise UserError(_(
                    "%(bill)s has only %(open).2f open; reload the bills.",
                    bill=line.bill_ref, open=current_open,
                ))
        return lines

    def _cc_ch_split_deductions(self, lines):
        """Spread every deduction over the bills in proportion to their allocation.

        Returns {receipt line: [(deduction type, amount)]}; the rounding rest goes to
        the last bill so each type's total is exact."""
        rounding = self.currency_id.rounding
        result = defaultdict(list)
        total = sum(lines.mapped("allocated_amount"))
        for deduction in self.deduction_ids:
            left = deduction.amount
            for index, line in enumerate(lines):
                if index == len(lines) - 1:
                    share = left
                else:
                    share = float_round(deduction.amount * line.allocated_amount / total, precision_rounding=rounding)
                    share = min(share, left)
                left -= share
                if not float_is_zero(share, precision_rounding=rounding):
                    result[line].append((deduction.type_id, share))
        for line in lines:
            deducted = sum(amount for _type, amount in result[line])
            if float_compare(deducted, line.allocated_amount, precision_rounding=rounding) > 0:
                raise UserError(_("Deductions are larger than the amount allocated to %s.", line.bill_ref))
        return result

    def action_post(self):
        engine = self.env["cc.textile.ch.sync"]
        for receipt in self:
            lines = receipt._cc_ch_check_postable()
            side = receipt._cc_ch_side()
            books = receipt.company_id._cc_ch_books()
            split = receipt._cc_ch_split_deductions(lines)
            partner = receipt.partner_id.commercial_partner_id
            cash_account = receipt.journal_id.default_account_id
            if not cash_account:
                raise UserError(_("Journal %s has no default account.", receipt.journal_id.display_name))
            label = receipt.name
            customer = receipt.partner_type == "customer"
            partner_account = books.cc_ch_receivable_account_id if customer else books.cc_ch_payable_account_id

            # Per-bill payment records keep the CH bills, commissions and
            # statements in step. They do not post anything themselves.
            PaymentModel = self.env[side["payment_model"]].sudo().with_context(cc_ch_from_receipt=True)
            for line in lines:
                bill = line._cc_ch_bill()
                if not bill:
                    continue
                deductions = split[line]
                cash_share = line.allocated_amount - sum(amount for _type, amount in deductions)
                PaymentModel.create({
                    "small_invoice_id": bill.id,
                    "name": receipt.name,
                    "date": receipt.date,
                    "method": receipt.method,
                    "amount": float_round(cash_share, precision_rounding=receipt.currency_id.rounding),
                    "reference": receipt.reference or receipt.name,
                    "cc_ch_receipt_id": receipt.id,
                    "deduction_ids": [
                        Command.create({"type_id": dtype.id, "amount": amount, "note": receipt.name})
                        for dtype, amount in deductions
                    ],
                })

            deduction_by_account = defaultdict(float)
            for deduction in receipt.deduction_ids:
                account = receipt.company_id._cc_ch_deduction_account(deduction.type_id, receipt.partner_type)
                deduction_by_account[account] += deduction.amount
            move_lines = []
            money = {"account": cash_account, "partner": partner, "name": label}
            partner_lines = []
            for line in lines:
                bill = line._cc_ch_bill()
                vals = {"account": partner_account, "partner": partner, "name": f"{label} - {line.bill_ref}"}
                if bill:
                    vals[side["bill_field"]] = bill.id
                vals["credit" if customer else "debit"] = line.allocated_amount
                partner_lines.append(vals)
            if customer:
                move_lines.append({**money, "debit": receipt.amount})
                move_lines += [{"account": acc, "partner": partner, "name": label, "debit": amt}
                               for acc, amt in deduction_by_account.items()]
                move_lines += partner_lines
            else:
                move_lines += partner_lines
                move_lines.append({**money, "credit": receipt.amount})
                move_lines += [{"account": acc, "partner": partner, "name": label, "credit": amt}
                               for acc, amt in deduction_by_account.items()]
            move = engine._cc_ch_upsert_move(
                receipt.move_id, receipt.company_id, receipt.journal_id, receipt.date, receipt.name,
                move_lines, {"cc_ch_receipt_id": receipt.id},
            )
            receipt.write({"move_id": move.id, "state": "posted"})
            receipt._cc_ch_reconcile(lines, move, partner_account, side["bill_field"])
        return True

    def _cc_ch_reconcile(self, lines, move, partner_account, bill_field):
        engine = self.env["cc.textile.ch.sync"]
        bills = lines.small_invoice_id if bill_field == "cc_ch_small_invoice_id" else lines.purchase_small_invoice_id
        engine._cc_ch_reconcile_bills(bills, partner_account, bill_field)
        # Opening dues (no CH bill behind them): match by amount.
        free = move.sudo().line_ids.filtered(
            lambda l: l.account_id == partner_account and not l[bill_field] and not l.reconciled
        )
        for line in lines.filtered(lambda l: not l._cc_ch_bill()):
            target = line.move_line_id.sudo()
            candidate = free.filtered(
                lambda l: float_compare(abs(l.balance), line.allocated_amount, precision_rounding=self.currency_id.rounding) == 0
            )[:1]
            if candidate and not target.reconciled:
                (target | candidate).with_context(cc_ch_sync=True).reconcile()
                free -= candidate

    def action_cancel(self):
        engine = self.env["cc.textile.ch.sync"]
        for receipt in self.filtered(lambda r: r.state == "posted"):
            side = receipt._cc_ch_side()
            if not self.env.user.has_group(side["manager_group"]) and not self.env.su:
                raise UserError(_("Only managers can cancel CH receipts and payments."))
            for payments in (receipt.payment_ids, receipt.purchase_payment_ids):
                payments.filtered(lambda p: p.state == "active").sudo().with_context(
                    cc_ch_from_receipt=True
                ).write({"state": "cancelled"})
            if receipt.move_id:
                engine._cc_ch_cancel_move(receipt.move_id)
            receipt.state = "cancelled"
        self.filtered(lambda r: r.state == "draft").write({"state": "cancelled"})
        return True

    def action_draft(self):
        for receipt in self:
            if receipt.state != "cancelled":
                raise UserError(_("Only cancelled receipts can be reset to draft."))
            for payments in (receipt.payment_ids, receipt.purchase_payment_ids):
                # Keep the cancelled bill receipts as history, detached from the receipt.
                payments.sudo().with_context(cc_ch_from_receipt=True).write({"cc_ch_receipt_id": False})
            receipt.write({"state": "draft", "move_id": False})
            receipt.line_ids.unlink()
            receipt.action_load_bills()
        return True

    def unlink(self):
        if any(receipt.state == "posted" for receipt in self):
            raise UserError(_("Cancel a posted CH receipt instead of deleting it."))
        return super().unlink()

    def action_view_move(self):
        self.ensure_one()
        return self.move_id._get_records_action() if self.move_id else False

    @api.model
    def _cc_ch_action_from_bills(self, bills):
        """'Receive CH Payment' on selected CH bills of one party."""
        if not bills:
            raise UserError(_("Select at least one CH bill."))
        partners = bills.mapped("partner_id.commercial_partner_id")
        if len(partners) != 1:
            raise UserError(_("Select CH bills of a single party."))
        side = "customer" if bills._name == "cc.textile.small.invoice" else "supplier"
        bill_field = SIDES[side]["bill_field"]
        open_bills = bills.filtered(lambda bill: bill.state == "confirmed")
        if not open_bills:
            raise UserError(_("The selected CH bills are already settled."))
        receipt = self.create({
            "partner_type": side,
            "partner_id": partners.id,
            "company_id": open_bills[:1].company_id.id,
        })
        lines = receipt._cc_ch_open_lines().filtered(lambda line: line.sudo()[bill_field] in open_bills)
        receipt.line_ids = [
            Command.create({"move_line_id": line.id, "allocated_amount": abs(line.amount_residual)}) for line in lines
        ]
        receipt.amount = sum(receipt.line_ids.mapped("allocated_amount"))
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": receipt.id,
            "view_mode": "form",
            "target": "current",
        }


class CcTextileChReceiptLine(models.Model):
    _name = "cc.textile.ch.receipt.line"
    _description = "CH Receipt Bill Line"
    _order = "due_date, bill_date, id"

    receipt_id = fields.Many2one("cc.textile.ch.receipt", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="receipt_id.company_id", store=True, readonly=True, index=True)
    currency_id = fields.Many2one(related="receipt_id.currency_id")
    move_line_id = fields.Many2one("account.move.line", string="Open Item", required=True, ondelete="restrict")
    small_invoice_id = fields.Many2one(
        "cc.textile.small.invoice", compute="_compute_bill", store=True, string="CH Sales Bill"
    )
    purchase_small_invoice_id = fields.Many2one(
        "cc.textile.purchase.small.invoice", compute="_compute_bill", store=True, string="CH Purchase Bill"
    )
    bill_ref = fields.Char(compute="_compute_bill", store=True, string="Bill")
    bill_date = fields.Date(compute="_compute_bill", store=True)
    due_date = fields.Date(compute="_compute_bill", store=True)
    original_amount = fields.Monetary(compute="_compute_bill", store=True, currency_field="currency_id")
    open_amount = fields.Monetary(compute="_compute_bill", store=True, currency_field="currency_id",
                                  string="Open")
    allocated_amount = fields.Monetary(currency_field="currency_id", string="Allocate")

    @api.depends("move_line_id")
    def _compute_bill(self):
        for line in self:
            aml = line.move_line_id.sudo()
            line.small_invoice_id = aml.cc_ch_small_invoice_id
            line.purchase_small_invoice_id = aml.cc_ch_purchase_small_invoice_id
            bill = aml.cc_ch_small_invoice_id or aml.cc_ch_purchase_small_invoice_id
            line.bill_ref = bill.name if bill else (aml.name or aml.move_id.name)
            line.bill_date = (bill.invoice_date if bill else False) or aml.date
            line.due_date = aml.date_maturity or line.bill_date
            line.original_amount = abs(aml.balance)
            line.open_amount = abs(aml.amount_residual)

    def _cc_ch_bill(self):
        self.ensure_one()
        return self.small_invoice_id or self.purchase_small_invoice_id

    def action_allocate_full(self):
        for line in self:
            line.allocated_amount = line.open_amount
        return True


class CcTextileChReceiptDeduction(models.Model):
    _name = "cc.textile.ch.receipt.deduction"
    _description = "CH Receipt Deduction"
    _order = "id"

    receipt_id = fields.Many2one("cc.textile.ch.receipt", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="receipt_id.company_id", store=True, readonly=True, index=True)
    currency_id = fields.Many2one(related="receipt_id.currency_id")
    type_id = fields.Many2one("cc.textile.small.bill.deduction.type", string="Type", required=True, ondelete="restrict")
    amount = fields.Monetary(required=True, currency_field="currency_id")
    note = fields.Char()
