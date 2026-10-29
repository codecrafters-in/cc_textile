from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero, format_date
from odoo.tools.misc import formatLang


class CcTextilePurchaseSmallInvoice(models.Model):
    _name = "cc.textile.purchase.small.invoice"
    _description = "Purchase Small Bill Invoice"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "invoice_date desc, id desc"

    name = fields.Char(default="New", copy=False, readonly=True)
    account_move_id = fields.Many2one(
        "account.move",
        string="Vendor Bill",
        ondelete="restrict",
        index=True,
        tracking=True,
        help="Vendor bill this small bill was split from. Empty for standalone "
        "cash bills issued from a full cash purchase order.",
    )
    purchase_order_id = fields.Many2one(
        "purchase.order",
        string="Purchase Order",
        required=True,
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    small_bill_id = fields.Many2one(
        "cc.textile.purchase.small.bill", string="Small Bill", ondelete="restrict"
    )
    cc_textile_is_standalone = fields.Boolean(
        compute="_compute_cc_textile_is_standalone",
        string="Cash Bill",
        store=True,
        help="Standalone cash bill of a full cash purchase order (no vendor bill behind it).",
    )
    partner_id = fields.Many2one(
        "res.partner",
        compute="_compute_partner_id",
        store=True,
        readonly=True,
        string="Vendor",
    )
    user_id = fields.Many2one(
        related="purchase_order_id.user_id", string="Purchase Representative", store=True, readonly=True
    )
    company_id = fields.Many2one(
        "res.company",
        compute="_compute_company_currency",
        store=True,
        readonly=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_company_currency",
        store=True,
        readonly=True,
    )
    invoice_date = fields.Date(
        string="Bill Date",
        compute="_compute_invoice_date",
        store=True,
        readonly=False,
        copy=False,
    )
    cc_textile_lr_no = fields.Char(string="LR No", copy=False)
    cc_textile_vendor_bill_ref = fields.Char(string="Vendor Bill Ref", copy=False)
    cc_textile_package_count = fields.Integer(string="No of Packages", copy=False)
    cc_textile_total_set = fields.Integer(string="Total Set", copy=False)
    state = fields.Selection(
        [
            ("confirmed", "Confirmed"),
            ("done", "Done"),
            ("cancelled", "Cancelled"),
        ],
        default="confirmed",
        required=True,
        tracking=True,
    )
    line_ids = fields.One2many(
        "cc.textile.purchase.small.invoice.line", "small_invoice_id", string="Lines", copy=True
    )
    payment_ids = fields.One2many(
        "cc.textile.purchase.small.invoice.payment", "small_invoice_id", string="Payments", copy=False
    )
    deduction_ids = fields.One2many(
        "cc.textile.purchase.small.invoice.payment.deduction",
        "small_invoice_id",
        string="Deductions",
        readonly=True,
        copy=False,
    )
    total_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Total Amount",
        tracking=True,
    )
    paid_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Paid Amount",
    )
    deduction_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Total Deductions",
    )
    settled_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Settled Amount",
        help="Amount paid plus deductions taken; the bill is settled when this reaches the total.",
    )
    remaining_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Amount Due",
    )
    payment_state = fields.Selection(
        [
            ("not_paid", "Not Paid"),
            ("partial", "Partially Paid"),
            ("paid", "Paid"),
        ],
        compute="_compute_amounts",
        store=True,
        string="Payment State",
    )
    note = fields.Text()

    _account_move_purchase_order_unique = models.Constraint(
        "UNIQUE(account_move_id, purchase_order_id)",
        "A purchase small bill already exists for this vendor bill and purchase order.",
    )

    @api.depends("account_move_id")
    def _compute_cc_textile_is_standalone(self):
        for invoice in self:
            invoice.cc_textile_is_standalone = not invoice.account_move_id

    @api.depends("account_move_id.partner_id", "purchase_order_id.partner_id")
    def _compute_partner_id(self):
        for invoice in self:
            invoice.partner_id = invoice.account_move_id.partner_id or invoice.purchase_order_id.partner_id

    @api.depends(
        "account_move_id.company_id",
        "account_move_id.currency_id",
        "purchase_order_id.company_id",
        "purchase_order_id.currency_id",
    )
    def _compute_company_currency(self):
        for invoice in self:
            source = invoice.account_move_id or invoice.purchase_order_id
            invoice.company_id = source.company_id
            invoice.currency_id = source.currency_id

    @api.depends("account_move_id.invoice_date")
    def _compute_invoice_date(self):
        for invoice in self:
            if invoice.account_move_id and invoice.account_move_id.invoice_date:
                invoice.invoice_date = invoice.account_move_id.invoice_date
            elif not invoice.invoice_date:
                invoice.invoice_date = fields.Date.context_today(invoice)

    @api.constrains("account_move_id", "purchase_order_id", "state")
    def _check_standalone_unique(self):
        # The SQL unique constraint keys on account_move_id, which is NULL for
        # standalone cash bills — enforce their one-per-order rule here.
        for invoice in self:
            if invoice.account_move_id or invoice.state == "cancelled":
                continue
            if self.search_count([
                ("id", "!=", invoice.id),
                ("account_move_id", "=", False),
                ("purchase_order_id", "=", invoice.purchase_order_id.id),
                ("state", "!=", "cancelled"),
            ]):
                raise ValidationError(_("A cash bill already exists for this purchase order."))

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self.env.context.get("cc_textile_create_purchase_small_invoice"):
            raise UserError(_("Purchase small bills are created from vendor bills."))
        invoices = super().create(vals_list)
        # Numbered after the insert: company_id is computed from the vendor bill or
        # the purchase order, so it is only known once the record exists.  Drawing the
        # number in that company is what gives each branch its own series.
        sequence = self.env["ir.sequence"].sudo()
        for invoice in invoices:
            if invoice.name in (False, "New", "/"):
                invoice.name = (
                    sequence.with_company(invoice.company_id).next_by_code(
                        "cc.textile.purchase.small.invoice"
                    )
                    or "New"
                )
        return invoices

    def write(self, vals):
        protected_fields = {
            "account_move_id",
            "purchase_order_id",
            "small_bill_id",
            "line_ids",
        }
        gated_fields = {
            "state",
            "note",
            "invoice_date",
            "cc_textile_lr_no",
            "cc_textile_vendor_bill_ref",
            "cc_textile_package_count",
            "cc_textile_total_set",
        }
        if protected_fields.intersection(vals) or gated_fields.intersection(vals):
            self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if protected_fields.intersection(vals) and not self.env.context.get("cc_textile_create_purchase_small_invoice"):
            raise UserError(_("Purchase small bills are generated snapshots and cannot be edited."))
        if (
            "state" in vals
            and not self.env.context.get("cc_textile_sync_purchase_small_invoice_state")
            and not self.env.user.has_group("purchase.group_purchase_manager")
        ):
            raise UserError(_("Only Purchase Managers can change purchase small bill state."))
        return super().write(vals)

    @api.depends(
        "line_ids.small_bill_amount",
        "payment_ids.amount",
        "payment_ids.deduction_total",
        "payment_ids.state",
        "state",
    )
    def _compute_amounts(self):
        for invoice in self:
            total = sum(invoice.line_ids.mapped("small_bill_amount"))
            active_payments = invoice.payment_ids.filtered(lambda payment: payment.state == "active")
            paid = sum(active_payments.mapped("amount"))
            deduction = sum(active_payments.mapped("deduction_total"))
            if invoice.state == "cancelled":
                paid = 0.0
                deduction = 0.0
            settled = paid + deduction
            invoice.total_amount = total
            invoice.paid_amount = paid
            invoice.deduction_amount = deduction
            invoice.settled_amount = settled
            invoice.remaining_amount = max(total - settled, 0.0)
            # A bill not yet tied to its invoice / order has no currency of its own.
            rounding = (invoice.currency_id or invoice.env.company.currency_id).rounding
            if float_is_zero(settled, precision_rounding=rounding):
                invoice.payment_state = "not_paid"
            elif float_compare(settled, total, precision_rounding=rounding) >= 0:
                invoice.payment_state = "paid"
            else:
                invoice.payment_state = "partial"

    @api.constrains("line_ids")
    def _check_lines(self):
        for invoice in self:
            if not invoice.line_ids:
                raise ValidationError(_("Add at least one purchase small bill line."))

    def action_register_payment(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if self.state != "confirmed":
            raise UserError(_("Payments can only be added to confirmed purchase small bills."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Register Purchase Small Bill Payment"),
            "res_model": "cc.textile.purchase.small.invoice.payment",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_small_invoice_id": self.id,
                "default_amount": max(self.remaining_amount, 0.0),
            },
        }

    def action_view_invoice(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self.account_move_id:
            raise UserError(_("This cash bill has no vendor bill behind it."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Vendor Bill"),
            "res_model": "account.move",
            "res_id": self.account_move_id.id,
            "view_mode": "form",
        }

    def action_view_purchase_order(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        return {
            "type": "ir.actions.act_window",
            "name": _("Purchase Order"),
            "res_model": "purchase.order",
            "res_id": self.purchase_order_id.id,
            "view_mode": "form",
        }

    def _sync_state_from_payments(self):
        for invoice in self.filtered(lambda row: row.state in ("confirmed", "done")):
            if invoice.payment_state == "paid":
                invoice.with_context(cc_textile_sync_purchase_small_invoice_state=True).state = "done"
            elif invoice.state == "done":
                invoice.with_context(cc_textile_sync_purchase_small_invoice_state=True).state = "confirmed"

    def _cc_textile_raw_total(self):
        """Total from the snapshot lines, read straight from stored data. Safe to call
        from within constraints while total_amount is still being (re)computed."""
        self.ensure_one()
        return sum(self.line_ids.mapped("small_bill_amount"))

    def _cc_textile_raw_settled(self):
        """Cash paid + deductions across active payments, from raw fields only."""
        self.ensure_one()
        return sum(
            payment.amount + sum(payment.deduction_ids.mapped("amount"))
            for payment in self.payment_ids.filtered(lambda payment: payment.state == "active")
        )


class CcTextilePurchaseSmallInvoiceLine(models.Model):
    _name = "cc.textile.purchase.small.invoice.line"
    _description = "Purchase Small Bill Invoice Line"
    _order = "sequence, id"

    small_invoice_id = fields.Many2one("cc.textile.purchase.small.invoice", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="small_invoice_id.company_id", store=True, readonly=True, index=True)
    sequence = fields.Integer(default=10)
    account_move_line_id = fields.Many2one("account.move.line", string="Vendor Bill Line", ondelete="restrict")
    purchase_order_line_id = fields.Many2one("purchase.order.line", string="Purchase Order Line", ondelete="restrict")
    product_id = fields.Many2one("product.product", string="Product", readonly=True)
    name = fields.Char(required=True)
    product_uom_id = fields.Many2one("uom.uom", string="Unit of Measure", readonly=True)
    quantity = fields.Float(readonly=True)
    currency_id = fields.Many2one(related="small_invoice_id.currency_id", store=True, readonly=True)
    price_unit = fields.Float(readonly=True)
    discount = fields.Float(string="Discount (%)", readonly=True)
    billed_amount = fields.Monetary(currency_field="currency_id", readonly=True)
    small_bill_amount = fields.Monetary(required=True, currency_field="currency_id", readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self.env.context.get("cc_textile_create_purchase_small_invoice"):
            raise UserError(_("Purchase small bill lines are generated snapshots and cannot be created manually."))
        return super().create(vals_list)

    @api.constrains("small_bill_amount")
    def _check_small_bill_amount(self):
        for line in self:
            if float_compare(line.small_bill_amount, 0.0, precision_rounding=line.currency_id.rounding) <= 0:
                raise ValidationError(_("Purchase small bill amount must be greater than zero."))

    def write(self, vals):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self.env.context.get("cc_textile_create_purchase_small_invoice"):
            raise UserError(_("Purchase small bill lines are generated snapshots and cannot be edited."))
        return super().write(vals)

    def unlink(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self.env.context.get("cc_textile_create_purchase_small_invoice"):
            raise UserError(_("Purchase small bill lines are generated snapshots and cannot be deleted."))
        return super().unlink()


class CcTextilePurchaseSmallInvoicePayment(models.Model):
    _name = "cc.textile.purchase.small.invoice.payment"
    _description = "Purchase Small Bill Invoice Payment"
    _order = "date desc, id desc"

    name = fields.Char(
        string="Payment No.",
        copy=False,
        readonly=True,
        index="trigram",
        help="Payment number, drawn from the company's own series. Payments recorded "
        "before numbering was introduced have none.",
    )
    small_invoice_id = fields.Many2one("cc.textile.purchase.small.invoice", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="small_invoice_id.company_id", store=True, readonly=True, index=True)
    account_move_id = fields.Many2one(related="small_invoice_id.account_move_id", store=True, readonly=True)
    purchase_order_id = fields.Many2one(related="small_invoice_id.purchase_order_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="small_invoice_id.currency_id", readonly=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    method = fields.Selection(
        [
            ("cash", "Cash"),
            ("upi", "UPI"),
            ("bank", "Bank"),
            ("other", "Other"),
        ],
        default="cash",
        required=True,
    )
    amount = fields.Monetary(string="Amount Paid", required=True, currency_field="currency_id")
    reference = fields.Char()
    deduction_ids = fields.One2many(
        "cc.textile.purchase.small.invoice.payment.deduction",
        "payment_id",
        string="Deductions",
    )
    deduction_total = fields.Monetary(
        compute="_compute_settled_amount",
        store=True,
        currency_field="currency_id",
        string="Deductions Total",
    )
    settled_amount = fields.Monetary(
        compute="_compute_settled_amount",
        store=True,
        currency_field="currency_id",
        string="Total Settled",
        help="Amount paid plus all deductions recorded on this payment.",
    )
    state = fields.Selection(
        [
            ("active", "Active"),
            ("cancelled", "Cancelled"),
        ],
        default="active",
        required=True,
    )

    @api.depends("amount", "deduction_ids.amount")
    def _compute_settled_amount(self):
        for payment in self:
            deduction = sum(payment.deduction_ids.mapped("amount"))
            payment.deduction_total = deduction
            payment.settled_amount = payment.amount + deduction

    @api.depends("name", "date", "amount")
    def _compute_display_name(self):
        # Adding `name` makes it the record's display value. Payments recorded
        # before numbering existed have none, so fall back to date + amount rather
        # than showing a blank in the cancel wizard and other links.
        for payment in self:
            if payment.name:
                payment.display_name = payment.name
            else:
                payment.display_name = "%s - %s" % (
                    format_date(payment.env, payment.date),
                    formatLang(payment.env, payment.amount, currency_obj=payment.currency_id),
                )

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        payments = super().create(vals_list)
        sequence = self.env["ir.sequence"].sudo()
        for payment in payments:
            if not payment.name:
                payment.name = (
                    sequence.with_company(payment.small_invoice_id.company_id).next_by_code(
                        "cc.textile.purchase.small.invoice.payment"
                    )
                    or False
                )
        payments.small_invoice_id._sync_state_from_payments()
        return payments

    def write(self, vals):
        guarded_fields = {"date", "method", "amount", "reference", "state", "small_invoice_id"}
        if guarded_fields.intersection(vals):
            self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if "state" in vals and not self.env.user.has_group("purchase.group_purchase_manager"):
            raise UserError(_("Only Purchase Managers can cancel purchase small bill payments."))
        if "small_invoice_id" in vals:
            raise UserError(_("Move payments by deleting and recreating them on the correct purchase small bill."))
        editable_fields = {"date", "method", "amount", "reference"}
        active_locked = self.filtered(
            lambda payment: payment.state == "active"
            and payment.small_invoice_id.state != "confirmed"
            and editable_fields.intersection(vals)
        )
        if active_locked:
            raise UserError(_("Payments can only be edited while the purchase small bill is confirmed."))
        result = super().write(vals)
        if {"amount", "state", "deduction_ids"}.intersection(vals):
            self.small_invoice_id._sync_state_from_payments()
        return result

    def unlink(self):
        raise UserError(_("Cancel purchase small bill payments instead of deleting them."))

    def action_cancel(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self.env.user.has_group("purchase.group_purchase_manager"):
            raise UserError(_("Only Purchase Managers can cancel purchase small bill payments."))
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cancel Purchase Small Bill Payment"),
            "res_model": "cc.textile.purchase.small.invoice.payment.cancel.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_payment_id": self.id},
        }

    def _action_cancel_confirmed(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self:
            return True
        if not self.env.user.has_group("purchase.group_purchase_manager"):
            raise UserError(_("Only Purchase Managers can cancel purchase small bill payments."))
        self.filtered(lambda payment: payment.state == "active").write({"state": "cancelled"})
        return True

    # Deliberately NOT constrained on deduction_total: that field is (re)computed for every
    # payment on module upgrade, and re-validating this constraint then would wrongly reject
    # payments sitting on already-"done" (fully settled) bills. Adding/editing a deduction
    # is validated on the deduction line itself (see _check_amount there).
    @api.constrains("amount", "small_invoice_id", "state")
    def _check_amount(self):
        for payment in self:
            if payment.state == "cancelled":
                continue
            invoice = payment.small_invoice_id
            rounding = payment.currency_id.rounding
            payment_settled = payment.amount + sum(payment.deduction_ids.mapped("amount"))
            if float_compare(payment.amount, 0.0, precision_rounding=rounding) < 0:
                raise ValidationError(_("Amount paid cannot be negative."))
            if float_compare(payment_settled, 0.0, precision_rounding=rounding) <= 0:
                raise ValidationError(_("Record a paid amount or at least one deduction."))
            if invoice.state != "confirmed":
                raise ValidationError(_("Payments can only be added to confirmed purchase small bills."))
            if float_compare(invoice._cc_textile_raw_settled(), invoice._cc_textile_raw_total(), precision_rounding=rounding) > 0:
                raise ValidationError(_("Purchase small bill payments and deductions cannot exceed the total amount."))

    def action_save_and_close(self):
        return {"type": "ir.actions.act_window_close"}


class CcTextilePurchaseSmallInvoicePaymentDeduction(models.Model):
    _name = "cc.textile.purchase.small.invoice.payment.deduction"
    _description = "Purchase Small Bill Invoice Payment Deduction"
    _order = "id"

    payment_id = fields.Many2one(
        "cc.textile.purchase.small.invoice.payment",
        string="Payment",
        required=True,
        ondelete="cascade",
        index=True,
    )
    small_invoice_id = fields.Many2one(
        related="payment_id.small_invoice_id", store=True, readonly=True
    )
    company_id = fields.Many2one(related="payment_id.company_id", store=True, readonly=True, index=True)
    type_id = fields.Many2one(
        "cc.textile.small.bill.deduction.type",
        string="Type",
        required=True,
        ondelete="restrict",
    )
    currency_id = fields.Many2one(related="payment_id.currency_id", readonly=True)
    payment_date = fields.Date(related="payment_id.date", string="Date", readonly=True)
    payment_method = fields.Selection(related="payment_id.method", string="Method", readonly=True)
    payment_state = fields.Selection(related="payment_id.state", string="Payment Status", readonly=True)
    amount = fields.Monetary(required=True, currency_field="currency_id")
    note = fields.Char()

    @api.constrains("amount")
    def _check_amount(self):
        for deduction in self:
            rounding = deduction.currency_id.rounding
            if float_compare(deduction.amount, 0.0, precision_rounding=rounding) <= 0:
                raise ValidationError(_("Deduction amount must be greater than zero."))
            invoice = deduction.payment_id.small_invoice_id
            if float_compare(invoice._cc_textile_raw_settled(), invoice._cc_textile_raw_total(), precision_rounding=rounding) > 0:
                raise ValidationError(_("Purchase small bill payments and deductions cannot exceed the total amount."))

    def _check_editable(self):
        for deduction in self.filtered(lambda row: row.payment_id.state == "active"):
            if deduction.payment_id.small_invoice_id.state != "confirmed":
                raise UserError(_("Deductions can only be changed while the purchase small bill is confirmed."))

    # NOTE: deductions never trigger _sync_state_from_payments themselves. The parent
    # payment's create/write drives the sync at a safe point (after super()), so the bill
    # is not flipped to "done" mid-create while the payment's own constraints still run.
    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        deductions = super().create(vals_list)
        deductions._check_editable()
        return deductions

    def write(self, vals):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        self._check_editable()
        return super().write(vals)

    def unlink(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        self._check_editable()
        return super().unlink()
