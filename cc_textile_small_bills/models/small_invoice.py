from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero


class CcTextileSmallInvoice(models.Model):
    _name = "cc.textile.small.invoice"
    _description = "Small Bill Invoice"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "invoice_date desc, id desc"

    name = fields.Char(default="New", copy=False, readonly=True)
    account_move_id = fields.Many2one(
        "account.move",
        string="Invoice",
        required=True,
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    sale_order_id = fields.Many2one(
        "sale.order",
        string="Sale Order",
        required=True,
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    small_bill_id = fields.Many2one("cc.textile.small.bill", string="Small Bill", ondelete="restrict")
    partner_id = fields.Many2one(related="account_move_id.partner_id", store=True, readonly=True)
    user_id = fields.Many2one(related="sale_order_id.user_id", string="Salesperson", store=True, readonly=True)
    company_id = fields.Many2one(related="account_move_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="account_move_id.currency_id", store=True, readonly=True)
    invoice_date = fields.Date(related="account_move_id.invoice_date", store=True, readonly=True)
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
    line_ids = fields.One2many("cc.textile.small.invoice.line", "small_invoice_id", string="Lines", copy=True)
    payment_ids = fields.One2many("cc.textile.small.invoice.payment", "small_invoice_id", string="Payments", copy=False)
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

    _account_move_sale_order_unique = models.Constraint(
        "UNIQUE(account_move_id, sale_order_id)",
        "A small bill invoice already exists for this invoice and sale order.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if not self.env.context.get("cc_textile_create_small_invoice"):
            raise UserError(_("Small bill invoices are created from customer invoices."))
        sequence = self.env["ir.sequence"].sudo()
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = sequence.next_by_code("cc.textile.small.invoice") or "New"
        return super().create(vals_list)

    def write(self, vals):
        protected_fields = {
            "account_move_id",
            "sale_order_id",
            "small_bill_id",
            "line_ids",
        }
        if protected_fields.intersection(vals) or {"state", "note"}.intersection(vals):
            self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if protected_fields.intersection(vals) and not self.env.context.get("cc_textile_create_small_invoice"):
            raise UserError(_("Small bill invoices are generated snapshots and cannot be edited."))
        if (
            "state" in vals
            and not self.env.context.get("cc_textile_sync_small_invoice_state")
            and not self.env.user.has_group("sales_team.group_sale_manager")
        ):
            raise UserError(_("Only Sales Managers can change small invoice state."))
        return super().write(vals)

    @api.depends("line_ids.small_bill_amount", "payment_ids.amount", "payment_ids.state", "state")
    def _compute_amounts(self):
        for invoice in self:
            total = sum(invoice.line_ids.mapped("small_bill_amount"))
            paid = sum(invoice.payment_ids.filtered(lambda payment: payment.state == "active").mapped("amount"))
            if invoice.state == "cancelled":
                paid = 0.0
            invoice.total_amount = total
            invoice.paid_amount = paid
            invoice.remaining_amount = max(total - paid, 0.0)
            if float_is_zero(paid, precision_rounding=invoice.currency_id.rounding):
                invoice.payment_state = "not_paid"
            elif float_compare(paid, total, precision_rounding=invoice.currency_id.rounding) >= 0:
                invoice.payment_state = "paid"
            else:
                invoice.payment_state = "partial"

    @api.constrains("line_ids")
    def _check_lines(self):
        for invoice in self:
            if not invoice.line_ids:
                raise ValidationError(_("Add at least one small invoice line."))

    def action_register_payment(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if self.state != "confirmed":
            raise UserError(_("Payments can only be added to confirmed small bill invoices."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Register Small Invoice Payment"),
            "res_model": "cc.textile.small.invoice.payment",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_small_invoice_id": self.id,
                "default_amount": max(self.total_amount - self.paid_amount, 0.0),
            },
        }

    def action_view_invoice(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        return {
            "type": "ir.actions.act_window",
            "name": _("Invoice"),
            "res_model": "account.move",
            "res_id": self.account_move_id.id,
            "view_mode": "form",
        }

    def _sync_state_from_payments(self):
        for invoice in self.filtered(lambda row: row.state in ("confirmed", "done")):
            if invoice.payment_state == "paid":
                invoice.with_context(cc_textile_sync_small_invoice_state=True).state = "done"
            elif invoice.state == "done":
                invoice.with_context(cc_textile_sync_small_invoice_state=True).state = "confirmed"


class CcTextileSmallInvoiceLine(models.Model):
    _name = "cc.textile.small.invoice.line"
    _description = "Small Bill Invoice Line"
    _order = "sequence, id"

    small_invoice_id = fields.Many2one("cc.textile.small.invoice", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    account_move_line_id = fields.Many2one("account.move.line", string="Invoice Line", ondelete="restrict")
    sale_order_line_id = fields.Many2one("sale.order.line", string="Sale Order Line", ondelete="restrict")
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
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if not self.env.context.get("cc_textile_create_small_invoice"):
            raise UserError(_("Small invoice lines are generated snapshots and cannot be created manually."))
        return super().create(vals_list)

    @api.constrains("small_bill_amount")
    def _check_small_bill_amount(self):
        for line in self:
            if float_compare(line.small_bill_amount, 0.0, precision_rounding=line.currency_id.rounding) <= 0:
                raise ValidationError(_("Small invoice amount must be greater than zero."))

    def write(self, vals):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if not self.env.context.get("cc_textile_create_small_invoice"):
            raise UserError(_("Small invoice lines are generated snapshots and cannot be edited."))
        return super().write(vals)

    def unlink(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if not self.env.context.get("cc_textile_create_small_invoice"):
            raise UserError(_("Small invoice lines are generated snapshots and cannot be deleted."))
        return super().unlink()


class CcTextileSmallInvoicePayment(models.Model):
    _name = "cc.textile.small.invoice.payment"
    _description = "Small Bill Invoice Payment"
    _order = "date desc, id desc"

    small_invoice_id = fields.Many2one("cc.textile.small.invoice", required=True, ondelete="cascade")
    account_move_id = fields.Many2one(related="small_invoice_id.account_move_id", store=True, readonly=True)
    sale_order_id = fields.Many2one(related="small_invoice_id.sale_order_id", store=True, readonly=True)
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
    amount = fields.Monetary(required=True, currency_field="currency_id")
    reference = fields.Char()
    state = fields.Selection(
        [
            ("active", "Active"),
            ("cancelled", "Cancelled"),
        ],
        default="active",
        required=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        payments = super().create(vals_list)
        payments.small_invoice_id._sync_state_from_payments()
        return payments

    def write(self, vals):
        guarded_fields = {"date", "method", "amount", "reference", "state", "small_invoice_id"}
        if guarded_fields.intersection(vals):
            self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if "state" in vals and not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small-invoice payments."))
        if "small_invoice_id" in vals:
            raise UserError(_("Move payments by deleting and recreating them on the correct small invoice."))
        editable_fields = {"date", "method", "amount", "reference"}
        active_locked = self.filtered(
            lambda payment: payment.state == "active"
            and payment.small_invoice_id.state != "confirmed"
            and editable_fields.intersection(vals)
        )
        if active_locked:
            raise UserError(_("Payments can only be edited while the small invoice is confirmed."))
        result = super().write(vals)
        if {"amount", "state"}.intersection(vals):
            self.small_invoice_id._sync_state_from_payments()
        return result

    def unlink(self):
        raise UserError(_("Cancel small-invoice payments instead of deleting them."))

    def action_cancel(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small-invoice payments."))
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cancel Small Invoice Payment"),
            "res_model": "cc.textile.small.invoice.payment.cancel.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_payment_id": self.id},
        }

    def _action_cancel_confirmed(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if not self:
            return True
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small-invoice payments."))
        self.filtered(lambda payment: payment.state == "active").write({"state": "cancelled"})
        return True

    @api.constrains("amount", "small_invoice_id", "state")
    def _check_amount(self):
        for payment in self:
            if payment.state == "cancelled":
                continue
            if float_compare(payment.amount, 0.0, precision_rounding=payment.currency_id.rounding) <= 0:
                raise ValidationError(_("Payment amount must be greater than zero."))
            if payment.small_invoice_id.state != "confirmed":
                raise ValidationError(_("Payments can only be added to confirmed small bill invoices."))
            total_paid = sum(payment.small_invoice_id.payment_ids.filtered(lambda row: row.state == "active").mapped("amount"))
            if float_compare(
                total_paid,
                payment.small_invoice_id.total_amount,
                precision_rounding=payment.currency_id.rounding,
            ) > 0:
                raise ValidationError(_("Small invoice payments cannot exceed the total amount."))

    def action_save_and_close(self):
        return {"type": "ir.actions.act_window_close"}
