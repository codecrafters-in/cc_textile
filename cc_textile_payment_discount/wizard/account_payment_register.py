from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero

# Move types the discount / kasar section supports, and the side of the ledger it
# has to settle for each.
CUSTOMER_MOVE_TYPE = "out_invoice"
VENDOR_MOVE_TYPE = "in_invoice"


class AccountPaymentRegister(models.TransientModel):
    _inherit = "account.payment.register"

    cc_discount_available = fields.Boolean(
        compute="_compute_cc_discount_available",
        help="Technical: the discount / kasar section is only meaningful when paying "
        "a single customer invoice or a single vendor bill.",
    )
    cc_discount_is_vendor = fields.Boolean(
        compute="_compute_cc_discount_available",
        help="Technical: the document being settled is a vendor bill, so the discount "
        "is income and the payable side is the one to reconcile.",
    )
    cc_discount_amount = fields.Monetary(
        string="Discount / Kasar",
        currency_field="currency_id",
        help="Amount waived on this document. It is booked to the discount account and "
        "shown on the partner statement, while the cash 'Amount' is the money that "
        "actually moves.",
    )
    cc_discount_account_id = fields.Many2one(
        "account.account",
        string="Discount Account",
        compute="_compute_cc_discount_account_id",
        store=True,
        readonly=False,
        domain="[('account_type', 'not in', ('asset_receivable', 'liability_payable')), ('active', '=', True)]",
        help="Account the waived amount is booked to (a loss/discount account for "
        "customers, an income account for vendors).",
    )
    cc_discount_label = fields.Char(
        string="Discount Label",
        default="Discount / Kasar",
        help="Label shown on the discount journal item and the partner statement.",
    )

    @api.depends("can_edit_wizard", "payment_type", "line_ids.move_id", "early_payment_discount_mode")
    def _compute_cc_discount_available(self):
        for wizard in self:
            moves = wizard.line_ids.move_id
            customer_invoices = moves.filtered(lambda move: move.move_type == CUSTOMER_MOVE_TYPE)
            vendor_bills = moves.filtered(lambda move: move.move_type == VENDOR_MOVE_TYPE)
            usable = wizard.can_edit_wizard and not wizard.early_payment_discount_mode
            is_customer = usable and wizard.payment_type == "inbound" and len(customer_invoices) == 1
            is_vendor = usable and wizard.payment_type == "outbound" and len(vendor_bills) == 1
            wizard.cc_discount_available = bool(is_customer or is_vendor)
            wizard.cc_discount_is_vendor = bool(is_vendor)

    @api.depends("company_id", "cc_discount_is_vendor")
    def _compute_cc_discount_account_id(self):
        for wizard in self:
            company = wizard.company_id
            # Branches share the root company's chart; fall back to the root's account.
            if wizard.cc_discount_is_vendor:
                wizard.cc_discount_account_id = (
                    company.cc_vendor_discount_account_id
                    or company.root_id.cc_vendor_discount_account_id
                )
            else:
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
        """The discount already settles part of the document, so exclude it from the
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
        move_type = VENDOR_MOVE_TYPE if self.cc_discount_is_vendor else CUSTOMER_MOVE_TYPE
        invoices = self.line_ids.move_id.filtered(lambda move: move.move_type == move_type)
        if len(invoices) != 1:
            if self.cc_discount_is_vendor:
                raise UserError(_(
                    "A discount / kasar can only be applied when paying a single vendor "
                    "bill. Please register this payment bill by bill."
                ))
            raise UserError(_(
                "A discount / kasar can only be applied when paying a single customer "
                "invoice. Please register this payment invoice by invoice."
            ))
        return invoices

    def _cc_ensure_discount_account(self):
        """Resolve the discount account, provisioning it on first use if the
        post-init hook could not (see res_company._cc_textile_get_discount_account)."""
        self.ensure_one()
        if self.cc_discount_account_id:
            return self.cc_discount_account_id
        account = self.company_id._cc_textile_get_discount_account(
            is_vendor=self.cc_discount_is_vendor
        )
        if account:
            self.cc_discount_account_id = account.id
        return account

    def _cc_validate_discount(self, invoice):
        self.ensure_one()
        rounding = self.currency_id.rounding
        if self.currency_id != self.company_id.currency_id:
            if self.cc_discount_is_vendor:
                raise UserError(_(
                    "Booking a discount / kasar on a foreign-currency vendor bill is not "
                    "supported. Please use a debit note instead."
                ))
            raise UserError(_(
                "Booking a discount / kasar on a foreign-currency invoice is not "
                "supported. Please use a credit note instead."
            ))
        if not self._cc_ensure_discount_account():
            if self.cc_discount_is_vendor:
                raise UserError(_(
                    "Please set a Vendor Discount / Kasar account (Accounting Settings > "
                    "Customer Payments) before taking a discount."
                ))
            raise UserError(_(
                "Please set a Discount / Kasar account (Accounting Settings > Customer "
                "Payments) before giving a discount."
            ))
        due = self.source_amount_currency or self.source_amount
        if float_compare(self.cc_discount_amount, due, precision_rounding=rounding) >= 0:
            if self.cc_discount_is_vendor:
                raise UserError(_(
                    "The discount (%(discount)s) cannot be equal to or greater than the "
                    "amount due (%(due)s). To waive the whole balance, use a debit note.",
                    discount=self.cc_discount_amount,
                    due=due,
                ))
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
        """Post a misc entry and reconcile it with the document.

        Customer invoice: Dr discount (expense) / Cr receivable.
        Vendor bill:      Dr payable / Cr discount (income).
        """
        self.ensure_one()
        is_vendor = self.cc_discount_is_vendor
        counterpart_type = "liability_payable" if is_vendor else "asset_receivable"
        open_lines = invoice.line_ids.filtered(
            lambda line: line.account_id.account_type == counterpart_type and not line.reconciled
        )
        if not open_lines:
            if is_vendor:
                raise UserError(_("The vendor bill %s has no open payable amount to discount.", invoice.name))
            raise UserError(_("The invoice %s has no open receivable amount to discount.", invoice.name))
        counterpart_account = open_lines[0].account_id
        partner = invoice.commercial_partner_id or self.partner_id
        discount = self.cc_discount_amount
        label = self.cc_discount_label or _("Discount / Kasar")
        ref = "%s - %s" % (label, invoice.name)
        # The move belongs to the invoice's company (so its counterpart line matches
        # and reconciles); the general journal lives on that company's accounting root.
        company = invoice.company_id
        journal = self.env["account.journal"]._cc_get_or_create_general_journal(company)

        if is_vendor:
            # Settle part of what we owe against a discount received (income).
            counterpart_vals = {"name": ref, "debit": discount, "credit": 0.0}
            discount_vals = {"name": label, "debit": 0.0, "credit": discount}
        else:
            counterpart_vals = {"name": ref, "debit": 0.0, "credit": discount}
            discount_vals = {"name": label, "debit": discount, "credit": 0.0}

        discount_move = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": journal.id,
            "date": self.payment_date,
            "ref": ref,
            "company_id": company.id,
            "line_ids": [
                Command.create(dict(
                    discount_vals,
                    account_id=self.cc_discount_account_id.id,
                    partner_id=partner.id,
                )),
                Command.create(dict(
                    counterpart_vals,
                    account_id=counterpart_account.id,
                    partner_id=partner.id,
                )),
            ],
        })
        discount_move.action_post()

        discount_counterpart_line = discount_move.line_ids.filtered(
            lambda line: line.account_id == counterpart_account
        )
        (open_lines + discount_counterpart_line).reconcile()
        return discount_move

    def action_create_payments(self):
        if not self._cc_discount_is_active():
            return super().action_create_payments()

        invoice = self._cc_get_discount_invoice()
        self._cc_validate_discount(invoice)
        # Book + reconcile the discount first so the document's residual drops by the
        # discount amount; the standard payment then settles the remaining cash.
        self._cc_create_discount_entry(invoice)
        return super().action_create_payments()
