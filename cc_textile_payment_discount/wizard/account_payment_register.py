from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero


class AccountPaymentRegister(models.TransientModel):
    _inherit = "account.payment.register"

    cc_discount_available = fields.Boolean(
        compute="_compute_cc_discount_available",
        help="Technical: the discount / kasar section is only meaningful when paying "
        "a single customer invoice.",
    )
    cc_discount_amount = fields.Monetary(
        string="Discount / Kasar",
        currency_field="currency_id",
        help="Amount you are waiving on this invoice. It is booked to the discount "
        "account and shown to the customer on the statement, while the cash 'Amount' "
        "is the money you actually received.",
    )
    cc_discount_account_id = fields.Many2one(
        "account.account",
        string="Discount Account",
        compute="_compute_cc_discount_account_id",
        store=True,
        readonly=False,
        domain="[('account_type', 'not in', ('asset_receivable', 'liability_payable')), ('active', '=', True)]",
        help="Account the waived amount is booked to (a loss/discount account).",
    )
    cc_discount_label = fields.Char(
        string="Discount Label",
        default="Discount / Kasar",
        help="Label shown on the discount journal item and the customer statement.",
    )

    @api.depends("can_edit_wizard", "payment_type", "line_ids.move_id", "early_payment_discount_mode")
    def _compute_cc_discount_available(self):
        for wizard in self:
            invoices = wizard.line_ids.move_id.filtered(lambda move: move.move_type == "out_invoice")
            wizard.cc_discount_available = bool(
                wizard.can_edit_wizard
                and wizard.payment_type == "inbound"
                and not wizard.early_payment_discount_mode
                and len(invoices) == 1
            )

    @api.depends("company_id")
    def _compute_cc_discount_account_id(self):
        for wizard in self:
            company = wizard.company_id
            # Branches share the root company's chart; fall back to the root's account.
            wizard.cc_discount_account_id = (
                company.cc_discount_account_id
                or company.root_id.cc_discount_account_id
            )

    @api.onchange("cc_discount_amount")
    def _onchange_cc_discount_amount(self):
        """Keep the cash 'Amount' in step: amount = amount due - discount."""
        if not self.cc_discount_available:
            return
        due = self.source_amount_currency or self.source_amount
        if not due:
            return
        new_amount = max(due - (self.cc_discount_amount or 0.0), 0.0)
        self.amount = new_amount
        # Flag it as a user-chosen amount so the core wizard does not recompute it
        # back to the full amount due.
        self.custom_user_amount = new_amount
        self.custom_user_currency_id = self.currency_id

    @api.depends("can_edit_wizard", "amount", "installments_mode", "cc_discount_amount", "cc_discount_available")
    def _compute_payment_difference(self):
        """The discount already settles part of the bill, so exclude it from the
        core 'Payment Difference'. When cash + discount = amount due, the difference
        is 0 and the Keep-open / Mark-as-fully-paid (write-off) section disappears —
        preventing a second write-off on top of the discount."""
        super()._compute_payment_difference()
        for wizard in self:
            if wizard._cc_discount_is_active():
                wizard.payment_difference -= wizard.cc_discount_amount

    # ------------------------------------------------------------------
    # Discount booking
    # ------------------------------------------------------------------
    def _cc_discount_is_active(self):
        self.ensure_one()
        return self.cc_discount_available and not float_is_zero(
            self.cc_discount_amount, precision_rounding=self.currency_id.rounding
        )

    def _cc_get_discount_invoice(self):
        self.ensure_one()
        invoices = self.line_ids.move_id.filtered(lambda move: move.move_type == "out_invoice")
        if len(invoices) != 1:
            raise UserError(_(
                "A discount / kasar can only be applied when paying a single customer "
                "invoice. Please register this payment invoice by invoice."
            ))
        return invoices

    def _cc_validate_discount(self, invoice):
        self.ensure_one()
        rounding = self.currency_id.rounding
        if self.currency_id != self.company_id.currency_id:
            raise UserError(_(
                "Booking a discount / kasar on a foreign-currency invoice is not "
                "supported. Please use a credit note instead."
            ))
        if not self.cc_discount_account_id:
            raise UserError(_(
                "Please set a Discount / Kasar account (Accounting Settings > Customer "
                "Payments) before giving a discount."
            ))
        due = self.source_amount_currency or self.source_amount
        if float_compare(self.cc_discount_amount, due, precision_rounding=rounding) >= 0:
            raise UserError(_(
                "The discount (%(discount)s) cannot be equal to or greater than the "
                "amount due (%(due)s). To waive the whole balance, use a credit note.",
                discount=self.cc_discount_amount,
                due=due,
            ))
        if float_compare(self.amount + self.cc_discount_amount, due, precision_rounding=rounding) > 0:
            raise UserError(_(
                "The cash amount (%(amount)s) plus the discount (%(discount)s) is more "
                "than the amount due (%(due)s). Lower the amount or the discount.",
                amount=self.amount,
                discount=self.cc_discount_amount,
                due=due,
            ))
        if float_compare(self.amount, 0.0, precision_rounding=rounding) <= 0:
            raise UserError(_("Enter a cash amount greater than zero to register the payment."))

    def _cc_create_discount_entry(self, invoice):
        """Post a misc entry (Dr discount / Cr receivable) and reconcile it with the invoice."""
        self.ensure_one()
        receivable_lines = invoice.line_ids.filtered(
            lambda line: line.account_id.account_type == "asset_receivable" and not line.reconciled
        )
        if not receivable_lines:
            raise UserError(_("The invoice %s has no open receivable amount to discount.", invoice.name))
        receivable_account = receivable_lines[0].account_id
        partner = invoice.commercial_partner_id or self.partner_id
        discount = self.cc_discount_amount
        label = self.cc_discount_label or _("Discount / Kasar")
        ref = "%s - %s" % (label, invoice.name)
        # The move belongs to the invoice's company (so its receivable line matches
        # and reconciles); the general journal lives on that company's accounting root.
        company = invoice.company_id
        journal = self.env["account.journal"]._cc_get_or_create_general_journal(company)

        discount_move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": journal.id,
            "date": self.payment_date,
            "ref": ref,
            "company_id": company.id,
            "line_ids": [
                Command.create({
                    "name": label,
                    "account_id": self.cc_discount_account_id.id,
                    "partner_id": partner.id,
                    "debit": discount,
                    "credit": 0.0,
                }),
                Command.create({
                    "name": ref,
                    "account_id": receivable_account.id,
                    "partner_id": partner.id,
                    "debit": 0.0,
                    "credit": discount,
                }),
            ],
        })
        discount_move.action_post()

        discount_receivable_line = discount_move.line_ids.filtered(
            lambda line: line.account_id == receivable_account
        )
        (receivable_lines + discount_receivable_line).reconcile()
        return discount_move

    def action_create_payments(self):
        if not self._cc_discount_is_active():
            return super().action_create_payments()

        invoice = self._cc_get_discount_invoice()
        self._cc_validate_discount(invoice)
        # Book + reconcile the discount first so the invoice's residual drops by the
        # discount amount; the standard payment then settles the remaining cash.
        self._cc_create_discount_entry(invoice)
        return super().action_create_payments()
