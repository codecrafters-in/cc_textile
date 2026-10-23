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
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        tracking=True,
    )
    line_ids = fields.One2many("cc.textile.small.bill.line", "small_bill_id", string="Lines", copy=True)
    payment_ids = fields.One2many("cc.textile.small.bill.payment", "small_bill_id", string="Legacy Payments", copy=False)
    total_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Total Amount",
        tracking=True,
    )
    invoice_count = fields.Integer(compute="_compute_invoice_count", string="Invoices")
    note = fields.Text()

    def init(self):
        self.env.cr.execute("UPDATE cc_textile_small_bill SET state = 'confirmed' WHERE state = 'done'")

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        bills = super().create(vals_list)
        # Numbered after the insert: company_id is related to the sale order, so it
        # is only resolved once the record exists.  Drawing the number in the bill's
        # own company is what gives each branch its own series.
        sequence = self.env["ir.sequence"].sudo()
        for bill in bills:
            if bill.name in (False, "New", "/"):
                bill.name = (
                    sequence.with_company(bill.company_id).next_by_code("cc.textile.small.bill")
                    or "New"
                )
        return bills

    def write(self, vals):
        protected_fields = {
            "sale_order_id",
            "date",
            "state",
            "line_ids",
            "payment_ids",
            "note",
        }
        if protected_fields.intersection(vals):
            self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        return super().write(vals)

    @api.depends("line_ids.small_bill_amount", "state")
    def _compute_amounts(self):
        for bill in self:
            bill.total_amount = sum(bill.line_ids.mapped("small_bill_amount"))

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
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        for bill in self:
            if bill.sale_order_id._cc_textile_has_invoice():
                raise UserError(_("You cannot confirm a small bill after an invoice exists."))
            bill._check_confirmable_line_amounts()
            bill.state = "confirmed"
            bill._sync_sale_order_line_amounts()
        return True

    def action_cancel(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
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
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small bills."))
        if any(bill.sale_order_id._cc_textile_has_invoice() for bill in self):
            raise UserError(_("You cannot cancel a small bill after an invoice exists."))
        cash_invoices = self.env["cc.textile.small.invoice"].search([
            ("small_bill_id", "in", self.ids),
            ("account_move_id", "=", False),
            ("state", "!=", "cancelled"),
        ])
        paid_cash_invoices = cash_invoices.filtered(
            lambda invoice: any(payment.state == "active" for payment in invoice.payment_ids)
        )
        if paid_cash_invoices:
            raise UserError(_(
                "Cancel the payments on cash bill(s) %(bills)s before cancelling the small bill.",
                bills=", ".join(paid_cash_invoices.mapped("name")),
            ))
        affected_lines = self.line_ids.sale_order_line_id
        self.payment_ids.filtered(lambda payment: payment.state == "active")._action_cancel_confirmed()
        cash_invoices.with_context(cc_textile_sync_small_invoice_state=True).write({"state": "cancelled"})
        self.write({"state": "cancelled"})
        self._sync_sale_order_line_amounts(affected_lines)
        return True

    def action_register_payment(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        raise UserError(_("Small bill payments are registered from the Small Bill Invoice."))

    def action_view_invoices(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        invoices = self.sale_order_id.invoice_ids.filtered(lambda move: move.state != "cancel")
        return self.sale_order_id.action_view_invoice(invoices=invoices)

    def action_view_sale_order(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        return {
            "type": "ir.actions.act_window",
            "name": _("Sale Order"),
            "res_model": "sale.order",
            "res_id": self.sale_order_id.id,
            "view_mode": "form",
        }

    def _check_confirmable_line_amounts(self):
        for bill in self:
            for line in bill.line_ids:
                if line.sale_order_line_id.order_id != bill.sale_order_id:
                    raise ValidationError(_("Small-bill lines must belong to the selected sale order."))
            sale_lines = bill.line_ids.sale_order_line_id
            existing_lines = self.env["cc.textile.small.bill.line"].search([
                ("sale_order_line_id", "in", sale_lines.ids),
                ("small_bill_id.state", "=", "confirmed"),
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
                lambda line: line.small_bill_id.state == "confirmed"
            )
            if active_lines:
                original_amount = max(active_lines.mapped("original_amount"))
                small_bill_amount = sum(active_lines.mapped("small_bill_amount"))
                booked_amount = original_amount - small_bill_amount
            elif sale_line.order_id.cc_textile_full_cash:
                # Full-cash orders keep the 100% split even while no bill is
                # active (e.g. after a cancellation, before re-billing).
                continue
            else:
                own_lines = self.line_ids.filtered(lambda line: line.sale_order_line_id == sale_line)
                original_amount = max(own_lines.mapped("original_amount")) if own_lines else sale_line.price_subtotal
                booked_amount = original_amount
            sale_line._cc_textile_set_booked_subtotal(booked_amount)
        for order in (sale_lines.order_id | self.sale_order_id):
            if order.cc_textile_full_cash:
                continue
            active_lines = order.cc_textile_small_bill_ids.filtered(
                lambda bill: bill.state == "confirmed"
            ).line_ids.filtered(lambda line: not float_is_zero(line.original_amount, precision_rounding=line.currency_id.rounding))
            if active_lines:
                discount = max(active_lines.mapped(lambda line: line.small_bill_amount / line.original_amount * 100.0))
            else:
                discount = 0.0
            order.with_context(
                cc_textile_allow_small_bill_discount_sync=True,
                cc_textile_skip_small_bill_sync=True,
            ).cc_textile_small_bill_discount = discount


class CcTextileSmallBillLine(models.Model):
    _name = "cc.textile.small.bill.line"
    _description = "Small Bill Line"
    _order = "id"

    small_bill_id = fields.Many2one("cc.textile.small.bill", required=True, ondelete="cascade")
    sale_order_id = fields.Many2one(related="small_bill_id.sale_order_id", store=True, readonly=True)
    company_id = fields.Many2one(related="small_bill_id.company_id", store=True, readonly=True, index=True)
    sale_order_line_id = fields.Many2one("sale.order.line", string="Sale Order Line", required=True, ondelete="restrict")
    product_id = fields.Many2one(related="sale_order_line_id.product_id", store=True, readonly=True)
    product_uom_qty = fields.Float(related="sale_order_line_id.product_uom_qty", string="Quantity", readonly=True)
    currency_id = fields.Many2one(related="small_bill_id.currency_id", store=True, readonly=True)
    original_amount = fields.Monetary(required=True, currency_field="currency_id")
    billed_amount = fields.Monetary(required=True, currency_field="currency_id")
    small_bill_amount = fields.Monetary(required=True, currency_field="currency_id")

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        return super().create(vals_list)

    def _check_can_change_lines(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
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
        confirmed_bills = self.mapped("small_bill_id").filtered(lambda bill: bill.state == "confirmed")
        confirmed_bills._check_confirmable_line_amounts()


class CcTextileSmallBillPayment(models.Model):
    _name = "cc.textile.small.bill.payment"
    _description = "Small Bill Payment"
    _order = "date desc, id desc"

    small_bill_id = fields.Many2one("cc.textile.small.bill", required=True, ondelete="cascade")
    sale_order_id = fields.Many2one(related="small_bill_id.sale_order_id", store=True, readonly=True)
    company_id = fields.Many2one(related="small_bill_id.company_id", store=True, readonly=True, index=True)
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
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if not self.env.context.get("cc_textile_allow_legacy_small_bill_payment"):
            raise UserError(_("Small bill payments are registered from the Small Bill Invoice."))
        payments = super().create(vals_list)
        return payments

    def write(self, vals):
        guarded_fields = {"date", "method", "amount", "reference", "state", "small_bill_id"}
        if guarded_fields.intersection(vals):
            self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if "state" in vals and not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can cancel small-bill payments."))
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
        return super().write(vals)

    def unlink(self):
        raise UserError(_("Cancel small-bill payments instead of deleting them."))

    def action_cancel(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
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
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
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
