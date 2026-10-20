from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero


class AccountPaymentRegister(models.TransientModel):
    _inherit = "account.payment.register"

    cc_textile_is_purchase_small_bill_payment = fields.Boolean(string="Pay Purchase Small Bill")
    cc_textile_show_purchase_small_bill_payment = fields.Boolean(
        compute="_compute_cc_textile_purchase_small_bill_payment_fields"
    )
    cc_textile_purchase_standard_payment_amount = fields.Monetary(currency_field="currency_id")
    cc_textile_purchase_small_invoice_ids = fields.Many2many(
        "cc.textile.purchase.small.invoice",
        compute="_compute_cc_textile_purchase_small_bill_payment_fields",
        string="Purchase Small Bills",
    )
    cc_textile_purchase_small_invoice_total = fields.Monetary(
        compute="_compute_cc_textile_purchase_small_bill_payment_fields",
        string="Purchase Small Bill Total",
        currency_field="currency_id",
    )
    cc_textile_purchase_small_invoice_paid_amount = fields.Monetary(
        compute="_compute_cc_textile_purchase_small_bill_payment_fields",
        string="Purchase Small Bill Paid",
        currency_field="currency_id",
    )
    cc_textile_purchase_small_invoice_remaining_amount = fields.Monetary(
        compute="_compute_cc_textile_purchase_small_bill_payment_fields",
        string="Purchase Small Bill Due",
        currency_field="currency_id",
    )
    cc_textile_purchase_small_invoice_payment_state = fields.Selection(
        [
            ("none", "No Purchase Small Bill"),
            ("not_paid", "Not Paid"),
            ("partial", "Partially Paid"),
            ("paid", "Paid"),
        ],
        compute="_compute_cc_textile_purchase_small_bill_payment_fields",
        string="Purchase Small Bill Status",
    )

    @api.depends(
        "line_ids",
        "payment_type",
        "line_ids.move_id.cc_textile_purchase_small_invoice_ids.state",
        "line_ids.move_id.cc_textile_purchase_small_invoice_ids.total_amount",
        "line_ids.move_id.cc_textile_purchase_small_invoice_ids.paid_amount",
        "line_ids.move_id.cc_textile_purchase_small_invoice_ids.remaining_amount",
        "line_ids.move_id.cc_textile_purchase_small_invoice_ids.payment_state",
    )
    def _compute_cc_textile_purchase_small_bill_payment_fields(self):
        feature_enabled = self.env["res.config.settings"]._cc_textile_purchase_small_bills_enabled()
        for wizard in self:
            moves = wizard.line_ids.move_id.filtered(
                lambda move: move.move_type in ("in_invoice", "in_refund")
            )
            small_invoices = self.env["cc.textile.purchase.small.invoice"]
            if feature_enabled and wizard.payment_type == "outbound":
                small_invoices = moves.cc_textile_purchase_small_invoice_ids.filtered(
                    lambda invoice: invoice.state in ("confirmed", "done")
                )
            total = sum(small_invoices.mapped("total_amount"))
            paid = sum(small_invoices.mapped("paid_amount"))
            remaining = sum(small_invoices.mapped("remaining_amount"))
            payment_states = set(small_invoices.mapped("payment_state"))

            wizard.cc_textile_purchase_small_invoice_ids = small_invoices
            wizard.cc_textile_show_purchase_small_bill_payment = bool(small_invoices)
            wizard.cc_textile_purchase_small_invoice_total = total
            wizard.cc_textile_purchase_small_invoice_paid_amount = paid
            wizard.cc_textile_purchase_small_invoice_remaining_amount = remaining
            if not small_invoices:
                wizard.cc_textile_purchase_small_invoice_payment_state = "none"
            elif "not_paid" in payment_states:
                wizard.cc_textile_purchase_small_invoice_payment_state = "not_paid"
            elif "partial" in payment_states:
                wizard.cc_textile_purchase_small_invoice_payment_state = "partial"
            else:
                wizard.cc_textile_purchase_small_invoice_payment_state = "paid"

    @api.depends("cc_textile_is_purchase_small_bill_payment", "cc_textile_is_small_bill_payment")
    def _compute_cc_discount_available(self):
        """A CH payment books no journal entry, so a kasar cannot ride along with
        it — hide the discount / kasar section while either CH mode is on."""
        super()._compute_cc_discount_available()
        for wizard in self.filtered(
            lambda w: w.cc_textile_is_purchase_small_bill_payment or w.cc_textile_is_small_bill_payment
        ):
            wizard.cc_discount_available = False
            wizard.cc_discount_is_vendor = False

    @api.onchange("cc_textile_is_purchase_small_bill_payment")
    def _onchange_cc_textile_is_purchase_small_bill_payment(self):
        for wizard in self:
            if wizard.cc_textile_is_purchase_small_bill_payment:
                self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
                wizard.cc_textile_purchase_standard_payment_amount = wizard.amount
                wizard.amount = wizard.cc_textile_purchase_small_invoice_remaining_amount
            else:
                wizard.amount = wizard.cc_textile_purchase_standard_payment_amount or wizard.amount
                wizard.cc_textile_purchase_standard_payment_amount = 0.0

    def _cc_textile_get_purchase_small_invoice_payment_method(self):
        self.ensure_one()
        if self.journal_id.type == "cash":
            return "cash"
        if self.journal_id.type == "bank":
            return "bank"
        return "other"

    def _cc_textile_create_purchase_small_invoice_payments(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        small_invoices = self.cc_textile_purchase_small_invoice_ids.filtered(
            lambda invoice: invoice.state == "confirmed"
        )
        if not small_invoices:
            raise UserError(_("There is no unpaid purchase small bill to pay."))

        remaining_total = self.cc_textile_purchase_small_invoice_remaining_amount
        if float_is_zero(remaining_total, precision_rounding=self.currency_id.rounding):
            raise UserError(_("The purchase small bill is already paid."))
        if float_compare(self.amount, 0.0, precision_rounding=self.currency_id.rounding) <= 0:
            raise UserError(_("Enter an amount greater than zero for the purchase small bill payment."))
        if float_compare(self.amount, remaining_total, precision_rounding=self.currency_id.rounding) > 0:
            raise UserError(_("Purchase small bill payment cannot exceed the remaining amount."))

        amount_to_allocate = self.amount
        payments = self.env["cc.textile.purchase.small.invoice.payment"]
        method = self._cc_textile_get_purchase_small_invoice_payment_method()
        # Oldest bill first, and count deductions already given on each bill.
        for invoice in small_invoices.sorted(lambda inv: (inv.invoice_date or fields.Date.today(), inv.id)):
            remaining = max(invoice.remaining_amount, 0.0)
            if float_is_zero(remaining, precision_rounding=invoice.currency_id.rounding):
                continue
            amount = min(amount_to_allocate, remaining)
            payments |= payments.create({
                "small_invoice_id": invoice.id,
                "date": self.payment_date,
                "method": method,
                "amount": amount,
                "reference": self.communication,
            })
            amount_to_allocate -= amount
            if float_is_zero(amount_to_allocate, precision_rounding=invoice.currency_id.rounding):
                break
        return payments

    def action_create_payments(self):
        if not self.cc_textile_is_purchase_small_bill_payment:
            return super().action_create_payments()

        # The CH payment never books a journal entry, so super() (which handles the
        # standard payment, the sales CH branch and the kasar entry) must not run.
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        payments = self._cc_textile_create_purchase_small_invoice_payments()
        small_invoices = payments.small_invoice_id
        if len(small_invoices) == 1:
            return {
                "type": "ir.actions.act_window",
                "name": _("Purchase Small Bill"),
                "res_model": "cc.textile.purchase.small.invoice",
                "res_id": small_invoices.id,
                "view_mode": "form",
            }
        return {
            "type": "ir.actions.act_window",
            "name": _("Purchase Small Bills"),
            "res_model": "cc.textile.purchase.small.invoice",
            "view_mode": "list,form",
            "domain": [("id", "in", small_invoices.ids)],
        }
