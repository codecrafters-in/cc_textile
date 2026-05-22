from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero


class CcTextileSmallBill(models.Model):
    _name = "cc.textile.small.bill"
    _description = "Small Bills Register"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    name = fields.Char(default="New", copy=False, readonly=True)
    sale_order_id = fields.Many2one(
        "sale.order",
        string="Sale Order",
        required=True,
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    partner_id = fields.Many2one(related="sale_order_id.partner_id", store=True, readonly=True)
    user_id = fields.Many2one(related="sale_order_id.user_id", string="Salesperson", store=True, readonly=True)
    company_id = fields.Many2one(related="sale_order_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="sale_order_id.currency_id", store=True, readonly=True)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("confirmed", "Confirmed"),
            ("done", "Done"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        tracking=True,
    )
    line_ids = fields.One2many("cc.textile.small.bill.line", "small_bill_id", string="Lines", copy=True)
    payment_ids = fields.One2many("cc.textile.small.bill.payment", "small_bill_id", string="Payments", copy=False)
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
    invoice_count = fields.Integer(compute="_compute_invoice_count", string="Invoices")
    note = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        sequence = self.env["ir.sequence"].sudo()
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = sequence.next_by_code("cc.textile.small.bill") or "New"
        return super().create(vals_list)

    @api.depends("line_ids.small_bill_amount", "payment_ids.amount", "payment_ids.state", "state")
    def _compute_amounts(self):
        for bill in self:
            total = sum(bill.line_ids.mapped("small_bill_amount"))
            paid = sum(bill.payment_ids.filtered(lambda payment: payment.state == "active").mapped("amount"))
            if bill.state == "cancelled":
                paid = 0.0
            bill.total_amount = total
            bill.paid_amount = paid
            if float_is_zero(paid, precision_rounding=bill.currency_id.rounding):
                bill.payment_state = "not_paid"
            elif float_compare(paid, total, precision_rounding=bill.currency_id.rounding) >= 0:
                bill.payment_state = "paid"
            else:
                bill.payment_state = "partial"

    @api.depends("sale_order_id.invoice_ids.state")
    def _compute_invoice_count(self):
        for bill in self:
            bill.invoice_count = len(bill.sale_order_id.invoice_ids.filtered(lambda move: move.state != "cancel"))

    @api.constrains("line_ids")
    def _check_lines(self):
        for bill in self:
            if not bill.line_ids:
                raise ValidationError(_("Add at least one small-bill line."))

    def action_confirm(self):
        for bill in self:
            if bill.sale_order_id._cc_textile_has_invoice():
                raise UserError(_("You cannot confirm a small bill after an invoice exists."))
            bill._check_confirmable_line_amounts()
            bill.state = "confirmed"
            bill._sync_sale_order_line_amounts()
        return True

    def action_cancel(self):
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small bills."))
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cancel Small Bill"),
            "res_model": "cc.textile.small.bill.cancel.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_small_bill_id": self.id},
        }

    def _action_cancel_confirmed(self):
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small bills."))
        if any(bill.sale_order_id._cc_textile_has_invoice() for bill in self):
            raise UserError(_("You cannot cancel a small bill after an invoice exists."))
        affected_lines = self.line_ids.sale_order_line_id
        self.payment_ids.filtered(lambda payment: payment.state == "active")._action_cancel_confirmed()
        self.write({"state": "cancelled"})
        self._sync_sale_order_line_amounts(affected_lines)
        return True

    def action_register_payment(self):
        self.ensure_one()
        if self.state != "confirmed":
            raise UserError(_("Payments can only be added to confirmed small bills."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Register Small-Bill Payment"),
            "res_model": "cc.textile.small.bill.payment",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_small_bill_id": self.id,
                "default_amount": max(self.total_amount - self.paid_amount, 0.0),
            },
        }

    def action_view_invoices(self):
        self.ensure_one()
        invoices = self.sale_order_id.invoice_ids.filtered(lambda move: move.state != "cancel")
        return self.sale_order_id.action_view_invoice(invoices=invoices)

    def _check_confirmable_line_amounts(self):
        for bill in self:
            for line in bill.line_ids:
                if line.sale_order_line_id.order_id != bill.sale_order_id:
                    raise ValidationError(_("Small-bill lines must belong to the selected sale order."))
            sale_lines = bill.line_ids.sale_order_line_id
            existing_lines = self.env["cc.textile.small.bill.line"].search([
                ("sale_order_line_id", "in", sale_lines.ids),
                ("small_bill_id.state", "in", ("confirmed", "done")),
                ("small_bill_id", "not in", bill.ids),
            ])
            for sale_line in sale_lines:
                total_small_bill_amount = sum(
                    (existing_lines | bill.line_ids).filtered(
                        lambda line: line.sale_order_line_id == sale_line
                    ).mapped("small_bill_amount")
                )
                if float_compare(
                    total_small_bill_amount,
                    sale_line._cc_textile_get_original_subtotal(),
                    precision_rounding=sale_line.currency_id.rounding,
                ) > 0:
                    raise ValidationError(_(
                        "Small-bill amount for %(line)s cannot exceed the sale order line total.",
                        line=sale_line.display_name,
                    ))

    def _sync_sale_order_line_amounts(self, sale_lines=None):
        if sale_lines is None:
            sale_lines = self.line_ids.sale_order_line_id
        for sale_line in sale_lines:
            active_lines = sale_line.cc_textile_small_bill_line_ids.filtered(
                lambda line: line.small_bill_id.state in ("confirmed", "done")
            )
            if active_lines:
                original_amount = max(active_lines.mapped("original_amount"))
                small_bill_amount = sum(active_lines.mapped("small_bill_amount"))
                booked_amount = original_amount - small_bill_amount
            else:
                own_lines = self.line_ids.filtered(lambda line: line.sale_order_line_id == sale_line)
                original_amount = max(own_lines.mapped("original_amount")) if own_lines else sale_line.price_subtotal
                booked_amount = original_amount
            sale_line._cc_textile_set_booked_subtotal(booked_amount)

    def _sync_state_from_payments(self):
        for bill in self.filtered(lambda bill: bill.state in ("confirmed", "done")):
            if bill.payment_state == "paid":
                bill.state = "done"
            elif bill.state == "done":
                bill.state = "confirmed"


class CcTextileSmallBillLine(models.Model):
    _name = "cc.textile.small.bill.line"
    _description = "Small Bill Line"
    _order = "id"

    small_bill_id = fields.Many2one("cc.textile.small.bill", required=True, ondelete="cascade")
    sale_order_id = fields.Many2one(related="small_bill_id.sale_order_id", store=True, readonly=True)
    sale_order_line_id = fields.Many2one("sale.order.line", string="Sale Order Line", required=True, ondelete="restrict")
    product_id = fields.Many2one(related="sale_order_line_id.product_id", store=True, readonly=True)
    product_uom_qty = fields.Float(related="sale_order_line_id.product_uom_qty", string="Quantity", readonly=True)
    currency_id = fields.Many2one(related="small_bill_id.currency_id", store=True, readonly=True)
    original_amount = fields.Monetary(required=True, currency_field="currency_id")
    billed_amount = fields.Monetary(required=True, currency_field="currency_id")
    small_bill_amount = fields.Monetary(required=True, currency_field="currency_id")

    def _check_can_change_lines(self):
        locked_lines = self.filtered(lambda line: line.small_bill_id.state != "draft")
        if locked_lines:
            raise UserError(_("Small-bill lines can only be changed while the small bill is in draft."))

    def write(self, vals):
        self._check_can_change_lines()
        return super().write(vals)

    def unlink(self):
        self._check_can_change_lines()
        return super().unlink()

    @api.constrains("original_amount", "billed_amount", "small_bill_amount")
    def _check_split_amounts(self):
        for line in self:
            rounding = line.currency_id.rounding
            if float_compare(line.billed_amount, 0.0, precision_rounding=rounding) < 0:
                raise ValidationError(_("Billed amount cannot be negative."))
            if float_compare(line.small_bill_amount, 0.0, precision_rounding=rounding) <= 0:
                raise ValidationError(_("Small-bill amount must be greater than zero."))
            if float_compare(line.billed_amount + line.small_bill_amount, line.original_amount, precision_rounding=rounding):
                raise ValidationError(_("Billed and small-bill amounts must equal the original line amount."))

    @api.constrains("small_bill_id", "sale_order_line_id")
    def _check_sale_order_line_matches_bill(self):
        for line in self:
            if line.sale_order_line_id.order_id != line.small_bill_id.sale_order_id:
                raise ValidationError(_("Small-bill lines must belong to the selected sale order."))

    @api.constrains("small_bill_amount", "sale_order_line_id")
    def _check_confirmed_line_cap(self):
        confirmed_bills = self.mapped("small_bill_id").filtered(lambda bill: bill.state in ("confirmed", "done"))
        confirmed_bills._check_confirmable_line_amounts()


class CcTextileSmallBillPayment(models.Model):
    _name = "cc.textile.small.bill.payment"
    _description = "Small Bill Payment"
    _order = "date desc, id desc"

    small_bill_id = fields.Many2one("cc.textile.small.bill", required=True, ondelete="cascade")
    sale_order_id = fields.Many2one(related="small_bill_id.sale_order_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="small_bill_id.currency_id", readonly=True)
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
        payments = super().create(vals_list)
        payments.small_bill_id._sync_state_from_payments()
        return payments

    def write(self, vals):
        if "small_bill_id" in vals:
            raise UserError(_("Move payments by deleting and recreating them on the correct small bill."))
        editable_fields = {"date", "method", "amount", "reference"}
        active_locked = self.filtered(
            lambda payment: payment.state == "active"
            and payment.small_bill_id.state != "confirmed"
            and editable_fields.intersection(vals)
        )
        if active_locked:
            raise UserError(_("Payments can only be edited while the small bill is confirmed."))
        result = super().write(vals)
        if {"amount", "state"}.intersection(vals):
            self.small_bill_id._sync_state_from_payments()
        return result

    def unlink(self):
        raise UserError(_("Cancel small-bill payments instead of deleting them."))

    def action_cancel(self):
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small-bill payments."))
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cancel Small-Bill Payment"),
            "res_model": "cc.textile.small.bill.payment.cancel.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_payment_id": self.id},
        }

    def _action_cancel_confirmed(self):
        if not self:
            return True
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small-bill payments."))
        active_payments = self.filtered(lambda payment: payment.state == "active")
        active_payments.write({"state": "cancelled"})
        return True

    @api.constrains("amount", "small_bill_id", "state")
    def _check_amount(self):
        for payment in self:
            if payment.state == "cancelled":
                continue
            if float_compare(payment.amount, 0.0, precision_rounding=payment.currency_id.rounding) <= 0:
                raise ValidationError(_("Payment amount must be greater than zero."))
            if payment.small_bill_id.state != "confirmed":
                raise ValidationError(_("Payments can only be added to confirmed small bills."))
            total_paid = sum(payment.small_bill_id.payment_ids.filtered(lambda row: row.state == "active").mapped("amount"))
            if float_compare(
                total_paid,
                payment.small_bill_id.total_amount,
                precision_rounding=payment.currency_id.rounding,
            ) > 0:
                raise ValidationError(_("Small-bill payments cannot exceed the total small-bill amount."))

    def action_save_and_close(self):
        return {"type": "ir.actions.act_window_close"}
