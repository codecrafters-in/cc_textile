"""Posting engine of the CH (kachha) books.

Every CH document owns at most one journal entry in a kachha journal. A document's
``_cc_ch_sync_move`` works out what that entry should look like right now and
creates, rebuilds in place, or cancels it — so it can be called any number of times
(on create, on every relevant write, from the backfill) and always converges.

All CH entries are plain ``entry`` moves: they never go through the invoice /
account.payment machinery (and the custom ``_post`` hooks hanging off it), carry no
product and no taxes, and their CH Debtors / Creditors lines are kept out of
follow-ups.
"""
import logging
from collections import defaultdict

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero, float_round

_logger = logging.getLogger(__name__)

CH_GROUP = "cc_textile_ch_accounting.group_ch_accounts"
SYNC_CONTEXT = {
    "cc_ch_sync": True,
    "tracking_disable": True,
    "mail_create_nosubscribe": True,
    "mail_notrack": True,
    "check_move_validity": True,
}


class CcTextileChSync(models.AbstractModel):
    _name = "cc.textile.ch.sync"
    _description = "CH Books posting engine"

    # ------------------------------------------------------------------
    # Entries
    # ------------------------------------------------------------------
    @api.model
    def _cc_ch_line_vals(self, line, currency):
        amount = float_round(line.get("debit", 0.0) - line.get("credit", 0.0), precision_rounding=currency.rounding)
        vals = {
            "name": line.get("name") or "/",
            "account_id": line["account"].id,
            "partner_id": line["partner"].id if line.get("partner") else False,
            "debit": amount if amount > 0 else 0.0,
            "credit": -amount if amount < 0 else 0.0,
            "tax_ids": [Command.clear()],
        }
        if line.get("date_maturity"):
            vals["date_maturity"] = line["date_maturity"]
        for key in ("cc_ch_small_invoice_id", "cc_ch_purchase_small_invoice_id", "cc_ch_commission_payout_id",
                    "cc_ch_is_advance"):
            if line.get(key):
                vals[key] = line[key]
        if line["account"].account_type in ("asset_receivable", "liability_payable"):
            vals["no_followup"] = True
        return vals

    @api.model
    def _cc_ch_signature(self, journal, date, line_vals):
        return (
            journal.id,
            fields.Date.to_date(date),
            sorted(
                (
                    vals["account_id"],
                    vals["partner_id"] or 0,
                    round(vals["debit"], 2),
                    round(vals["credit"], 2),
                    vals.get("cc_ch_small_invoice_id") or 0,
                    vals.get("cc_ch_purchase_small_invoice_id") or 0,
                    vals.get("cc_ch_commission_payout_id") or 0,
                )
                for vals in line_vals
            ),
        )

    @api.model
    def _cc_ch_move_signature(self, move):
        return (
            move.journal_id.id,
            move.date,
            sorted(
                (
                    line.account_id.id,
                    line.partner_id.id or 0,
                    round(line.debit, 2),
                    round(line.credit, 2),
                    line.cc_ch_small_invoice_id.id or 0,
                    line.cc_ch_purchase_small_invoice_id.id or 0,
                    line.cc_ch_commission_payout_id.id or 0,
                )
                for line in move.line_ids
            ),
        )

    @api.model
    def _cc_ch_upsert_move(self, move, company, journal, date, ref, lines, origin_vals):
        """Create, rebuild in place, or leave alone the CH entry ``move``.

        ``lines`` are dicts (account, partner, debit, credit, name, date_maturity,
        cc_ch_small_invoice_id, cc_ch_purchase_small_invoice_id). Zero lines are
        dropped. Returns the posted entry.
        """
        currency = company.currency_id
        lines = [
            line for line in lines
            if not float_is_zero(line.get("debit", 0.0) - line.get("credit", 0.0), precision_rounding=currency.rounding)
        ]
        if not lines:
            if move:
                self._cc_ch_cancel_move(move)
            return self.env["account.move"]
        line_vals = [self._cc_ch_line_vals(line, currency) for line in lines]
        Move = self.env["account.move"].sudo().with_company(company).with_context(**SYNC_CONTEXT)
        move = move.sudo().with_context(**SYNC_CONTEXT) if move else Move
        date = fields.Date.to_date(date) or fields.Date.context_today(self)
        if move and move.state == "posted" and self._cc_ch_move_signature(move) == self._cc_ch_signature(journal, date, line_vals):
            if move.ref != ref:
                move.ref = ref
            return move
        if move:
            move.line_ids.remove_move_reconcile()
            if move.state != "draft":
                move.button_draft()
            move.write({
                "journal_id": journal.id,
                "date": date,
                "ref": ref,
                "line_ids": [Command.clear()] + [Command.create(vals) for vals in line_vals],
                **origin_vals,
            })
        else:
            move = Move.create({
                "move_type": "entry",
                "company_id": company.id,
                "journal_id": journal.id,
                "date": date,
                "ref": ref,
                "line_ids": [Command.create(vals) for vals in line_vals],
                **origin_vals,
            })
        if move.journal_id != journal:
            # Guard against journal recomputation on cash-type journals.
            move.journal_id = journal
        move.action_post()
        return move

    @api.model
    def _cc_ch_cancel_move(self, move):
        move = move.sudo().with_context(**SYNC_CONTEXT)
        for entry in move.filtered(lambda m: m.state != "cancel"):
            entry.line_ids.remove_move_reconcile()
            try:
                with self.env.cr.savepoint():
                    entry.button_cancel()
            except UserError:
                # Locked period: keep the entry and cancel it with a reversal today.
                if entry.state == "posted":
                    entry._reverse_moves(
                        [{"date": fields.Date.context_today(self), "ref": _("Cancel %s", entry.name)}],
                        cancel=True,
                    )
        return True

    # ------------------------------------------------------------------
    # Reconciliation
    # ------------------------------------------------------------------
    @api.model
    def _cc_ch_reconcile_bills(self, bills, account, bill_field):
        if not bills or not account:
            return
        Line = self.env["account.move.line"].sudo().with_context(**SYNC_CONTEXT)
        lines = Line.search([
            (bill_field, "in", bills.ids),
            ("account_id", "=", account.id),
            ("parent_state", "=", "posted"),
            ("reconciled", "=", False),
        ])
        by_bill = defaultdict(lambda: Line.browse())
        for line in lines:
            by_bill[line[bill_field].id] |= line
        for bill_lines in by_bill.values():
            if bill_lines.filtered(lambda l: l.balance > 0) and bill_lines.filtered(lambda l: l.balance < 0):
                bill_lines.reconcile()

    # ------------------------------------------------------------------
    # Backfill of existing CH data
    # ------------------------------------------------------------------
    @api.model
    def _cc_ch_backfill(self, company=None, dry_run=False):
        """Book every existing CH bill and payment into the CH books. Only creates
        (or refreshes) journal entries: the CH bills, payments and deductions
        themselves are never modified, so commissions and statements stay as-is."""
        company = (company or self.env.company)._cc_ch_root()
        companies = self.env["res.company"].sudo().search([("id", "child_of", company.id)])
        company._cc_ch_books()
        summary = []
        for model_name, payment_model in (
            ("cc.textile.small.invoice", "cc.textile.small.invoice.payment"),
            ("cc.textile.purchase.small.invoice", "cc.textile.purchase.small.invoice.payment"),
        ):
            Bill = self.env[model_name].sudo().with_context(active_test=False)
            bills = Bill.search(
                [("company_id", "in", companies.ids), ("state", "in", ("confirmed", "done"))],
                order="invoice_date, id",
            )
            payments = self.env[payment_model].sudo().search(
                [
                    ("small_invoice_id", "in", bills.ids),
                    ("state", "=", "active"),
                ],
                order="date, id",
            )
            payments = payments.filtered(lambda payment: not payment.cc_ch_receipt_id)
            total = sum(bills.mapped("total_amount"))
            cash = sum(payments.mapped("amount"))
            deductions = sum(payments.mapped("deduction_total"))
            due = sum(bills.mapped("remaining_amount"))
            summary.append(_(
                "%(model)s: %(bills)s bills (%(total).2f), %(payments)s payments (cash %(cash).2f, deductions %(ded).2f), due %(due).2f",
                model=Bill._description, bills=len(bills), total=total, payments=len(payments),
                cash=cash, ded=deductions, due=due,
            ))
            if dry_run:
                continue
            bills._cc_ch_sync_move()
            payments._cc_ch_sync_move()
            mismatches = bills._cc_ch_check_balances()
            if mismatches:
                summary.append(_("Mismatch for: %s", ", ".join(mismatches)))
        payouts = self.env["cc.textile.agent.commission.payout"].sudo().search(
            [("company_id", "in", companies.ids), ("state", "in", ("confirmed", "partial", "paid"))], order="date, id"
        )
        commission_payments = payouts.payment_ids.filtered(lambda payment: payment.state == "active").sorted(lambda p: (p.date, p.id))
        summary.append(_(
            "Agent commission: %(payouts)s payouts (%(total).2f), %(payments)s payments (%(paid).2f)",
            payouts=len(payouts), total=sum(payouts.mapped("total_amount")),
            payments=len(commission_payments), paid=sum(commission_payments.mapped("amount")),
        ))
        if not dry_run:
            payouts._cc_ch_sync_move()
            commission_payments._cc_ch_sync_move()
        message = "\n".join(summary)
        _logger.info("CH Books backfill%s:\n%s", " (dry run)" if dry_run else "", message)
        return message


class CcTextileChBillMixin(models.AbstractModel):
    """CH bill (sales or purchase small invoice) → one CH sale / purchase entry."""

    _name = "cc.textile.ch.bill.mixin"
    _description = "CH Books bill mixin"

    _cc_ch_side = "customer"  # or "supplier"
    _cc_ch_bill_field = "cc_ch_small_invoice_id"

    cc_ch_move_id = fields.Many2one(
        "account.move",
        string="CH Entry",
        copy=False,
        readonly=True,
        index="btree_not_null",
        groups=CH_GROUP,
    )

    def _cc_ch_should_book(self):
        self.ensure_one()
        if self.state not in ("confirmed", "done"):
            return False
        if self.account_move_id and self.account_move_id.state != "posted":
            return False
        return not float_is_zero(self.total_amount, precision_rounding=self.currency_id.rounding or 0.01)

    def _cc_ch_partner(self):
        return self.partner_id.commercial_partner_id

    def _cc_ch_date(self):
        return self.invoice_date or (self.account_move_id and self.account_move_id.invoice_date) or fields.Date.context_today(self)

    def _cc_ch_move_lines(self, books):
        partner = self._cc_ch_partner()
        total = self.total_amount
        label = self.name
        if self.account_move_id:
            label = f"{self.name} ({self.account_move_id.name})"
        bill_link = {self._cc_ch_bill_field: self.id}
        due = (self.account_move_id and self.account_move_id.invoice_date_due) or self._cc_ch_date()
        if self._cc_ch_side == "customer":
            return books.cc_ch_sale_journal_id, [
                {"account": books.cc_ch_receivable_account_id, "partner": partner, "debit": total,
                 "name": label, "date_maturity": due, **bill_link},
                {"account": books.cc_ch_income_account_id, "partner": partner, "credit": total, "name": label},
            ]
        return books.cc_ch_purchase_journal_id, [
            {"account": books.cc_ch_expense_account_id, "partner": partner, "debit": total, "name": label},
            {"account": books.cc_ch_payable_account_id, "partner": partner, "credit": total,
             "name": label, "date_maturity": due, **bill_link},
        ]

    def _cc_ch_partner_account(self, books):
        return books.cc_ch_receivable_account_id if self._cc_ch_side == "customer" else books.cc_ch_payable_account_id

    def _cc_ch_sync_move(self):
        engine = self.env["cc.textile.ch.sync"]
        for bill in self.sudo():
            books = bill.company_id._cc_ch_books()
            move = bill.cc_ch_move_id
            if not bill._cc_ch_should_book():
                if move and move.state != "cancel" and bill.state == "cancelled":
                    engine._cc_ch_cancel_move(move)
                continue
            journal, lines = bill._cc_ch_move_lines(books)
            move = engine._cc_ch_upsert_move(
                move,
                bill.company_id,
                journal,
                bill._cc_ch_date(),
                bill.name,
                lines,
                {self._cc_ch_bill_field: bill.id},
            )
            if move != bill.cc_ch_move_id:
                bill.with_context(cc_ch_sync=True, cc_textile_create_small_invoice=True).cc_ch_move_id = move
            engine._cc_ch_reconcile_bills(bill, bill._cc_ch_partner_account(books), self._cc_ch_bill_field)
        return True

    def _cc_ch_check_balances(self):
        """Names of bills whose open CH Debtors/Creditors amount differs from their
        remaining amount."""
        mismatches = []
        for bill in self.sudo():
            books = bill.company_id._cc_ch_books()
            lines = self.env["account.move.line"].sudo().search([
                (self._cc_ch_bill_field, "=", bill.id),
                ("account_id", "=", bill._cc_ch_partner_account(books).id),
                ("parent_state", "=", "posted"),
            ])
            open_amount = abs(sum(lines.mapped("amount_residual")))
            if not bill._cc_ch_should_book():
                continue
            if float_compare(open_amount, bill.remaining_amount, precision_rounding=bill.currency_id.rounding) != 0:
                mismatches.append(f"{bill.name} (books {open_amount:.2f} / bill {bill.remaining_amount:.2f})")
        return mismatches


class CcTextileChPaymentMixin(models.AbstractModel):
    """CH single-bill payment (with deductions) → one CH receipt / payment entry."""

    _name = "cc.textile.ch.payment.mixin"
    _description = "CH Books payment mixin"

    _cc_ch_side = "customer"
    _cc_ch_bill_field = "cc_ch_small_invoice_id"
    _cc_ch_payment_field = "cc_ch_payment_id"

    cc_ch_move_id = fields.Many2one(
        "account.move",
        string="CH Entry",
        copy=False,
        readonly=True,
        index="btree_not_null",
        groups=CH_GROUP,
    )
    cc_ch_receipt_id = fields.Many2one(
        "cc.textile.ch.receipt",
        string="CH Receipt / Payment",
        copy=False,
        readonly=True,
        index="btree_not_null",
        groups=CH_GROUP,
    )

    def _cc_ch_move_lines(self, books):
        bill = self.small_invoice_id
        partner = bill._cc_ch_partner()
        journal = bill.company_id._cc_ch_journal_for_method(self.method)
        cash_account = journal.default_account_id
        label = f"{self.name or ''} {bill.name}".strip()
        bill_link = {self._cc_ch_bill_field: bill.id}
        deduction_by_account = defaultdict(float)
        for deduction in self.deduction_ids:
            account = bill.company_id._cc_ch_deduction_account(deduction.type_id, self._cc_ch_side)
            deduction_by_account[account] += deduction.amount
        settled = self.amount + sum(deduction_by_account.values())
        if self._cc_ch_side == "customer":
            lines = [{"account": cash_account, "partner": partner, "debit": self.amount, "name": label}]
            lines += [
                {"account": account, "partner": partner, "debit": amount, "name": label}
                for account, amount in deduction_by_account.items()
            ]
            lines.append({"account": books.cc_ch_receivable_account_id, "partner": partner,
                          "credit": settled, "name": label, **bill_link})
        else:
            lines = [{"account": books.cc_ch_payable_account_id, "partner": partner,
                      "debit": settled, "name": label, **bill_link}]
            lines.append({"account": cash_account, "partner": partner, "credit": self.amount, "name": label})
            lines += [
                {"account": account, "partner": partner, "credit": amount, "name": label}
                for account, amount in deduction_by_account.items()
            ]
        return journal, lines

    def _cc_ch_sync_move(self):
        engine = self.env["cc.textile.ch.sync"]
        for payment in self.sudo():
            if payment.cc_ch_receipt_id:
                continue  # booked by its receipt
            bill = payment.small_invoice_id
            books = bill.company_id._cc_ch_books()
            move = payment.cc_ch_move_id
            if payment.state != "active":
                if move and move.state != "cancel":
                    engine._cc_ch_cancel_move(move)
                continue
            journal, lines = payment._cc_ch_move_lines(books)
            move = engine._cc_ch_upsert_move(
                move,
                bill.company_id,
                journal,
                payment.date,
                payment.name or bill.name,
                lines,
                {self._cc_ch_payment_field: payment.id},
            )
            if move != payment.cc_ch_move_id:
                payment.with_context(cc_ch_sync=True).cc_ch_move_id = move
            engine._cc_ch_reconcile_bills(bill, bill._cc_ch_partner_account(books), self._cc_ch_bill_field)
        return True

    def _cc_ch_check_receipt_owned(self, vals=None):
        if self.env.context.get("cc_ch_from_receipt"):
            return
        guarded = {"amount", "state", "date", "method", "deduction_ids"}
        if vals is not None and not guarded.intersection(vals):
            return
        owned = self.sudo().filtered("cc_ch_receipt_id")
        if owned:
            raise UserError(_(
                "%(payments)s belong to CH receipt %(receipt)s. Change or cancel the receipt instead.",
                payments=", ".join(owned.mapped("display_name")),
                receipt=", ".join(owned.cc_ch_receipt_id.mapped("name")),
            ))
