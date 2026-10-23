from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero


class CcTextilePurchaseSmallBill(models.Model):
    _name = "cc.textile.purchase.small.bill"
    _description = "Purchase Small Bills Register"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    name = fields.Char(default="New", copy=False, readonly=True)
    purchase_order_id = fields.Many2one(
        "purchase.order",
        string="Purchase Order",
        required=True,
        ondelete="restrict",
        index=True,
        tracking=True,
    )
    partner_id = fields.Many2one(
        related="purchase_order_id.partner_id", string="Vendor", store=True, readonly=True
    )
    user_id = fields.Many2one(
        related="purchase_order_id.user_id", string="Purchase Representative", store=True, readonly=True
    )
    company_id = fields.Many2one(related="purchase_order_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="purchase_order_id.currency_id", store=True, readonly=True)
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
    line_ids = fields.One2many("cc.textile.purchase.small.bill.line", "small_bill_id", string="Lines", copy=True)
    total_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Total Amount",
        tracking=True,
    )
    invoice_count = fields.Integer(compute="_compute_invoice_count", string="Vendor Bills")
    note = fields.Text()

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        bills = super().create(vals_list)
        # Numbered after the insert: company_id is related to the purchase order, so
        # it is only resolved once the record exists.  Drawing the number in the
        # bill's own company is what gives each branch its own series.
        sequence = self.env["ir.sequence"].sudo()
        for bill in bills:
            if bill.name in (False, "New", "/"):
                bill.name = (
                    sequence.with_company(bill.company_id).next_by_code(
                        "cc.textile.purchase.small.bill"
                    )
                    or "New"
                )
        return bills

    def write(self, vals):
        protected_fields = {
            "purchase_order_id",
            "date",
            "state",
            "line_ids",
            "note",
        }
        if protected_fields.intersection(vals):
            self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        return super().write(vals)

    @api.depends("line_ids.small_bill_amount", "state")
    def _compute_amounts(self):
        for bill in self:
            bill.total_amount = sum(bill.line_ids.mapped("small_bill_amount"))

    @api.depends("purchase_order_id.invoice_ids.state")
    def _compute_invoice_count(self):
        for bill in self:
            bill.invoice_count = len(
                bill.purchase_order_id.invoice_ids.filtered(lambda move: move.state != "cancel")
            )

    @api.constrains("line_ids")
    def _check_lines(self):
        for bill in self:
            if not bill.line_ids:
                raise ValidationError(_("Add at least one small-bill line."))

    def action_confirm(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        for bill in self:
            if bill.purchase_order_id._cc_textile_has_invoice():
                raise UserError(_("You cannot confirm a small bill after a vendor bill exists."))
            bill._check_confirmable_line_amounts()
            bill.state = "confirmed"
            bill._sync_purchase_order_line_amounts()
        return True

    def action_cancel(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self.env.user.has_group("purchase.group_purchase_manager"):
            raise UserError(_("Only Purchase Managers can cancel purchase small bills."))
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Cancel Purchase Small Bill"),
            "res_model": "cc.textile.purchase.small.bill.cancel.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_small_bill_id": self.id},
        }

    def _action_cancel_confirmed(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self.env.user.has_group("purchase.group_purchase_manager"):
            raise UserError(_("Only Purchase Managers can cancel purchase small bills."))
        if any(bill.purchase_order_id._cc_textile_has_invoice() for bill in self):
            raise UserError(_("You cannot cancel a small bill after a vendor bill exists."))
        cash_invoices = self.env["cc.textile.purchase.small.invoice"].search([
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
        affected_lines = self.line_ids.purchase_order_line_id
        cash_invoices.with_context(cc_textile_sync_purchase_small_invoice_state=True).write({"state": "cancelled"})
        self.write({"state": "cancelled"})
        self._sync_purchase_order_line_amounts(affected_lines)
        return True

    def action_register_payment(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        raise UserError(_("Purchase small bill payments are registered from the Purchase Small Bill."))

    def action_view_invoices(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        invoices = self.purchase_order_id.invoice_ids.filtered(lambda move: move.state != "cancel")
        return {
            "type": "ir.actions.act_window",
            "name": _("Vendor Bills"),
            "res_model": "account.move",
            "domain": [("id", "in", invoices.ids)],
            "view_mode": "list,form",
            "context": {"create": False},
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

    def _check_confirmable_line_amounts(self):
        for bill in self:
            for line in bill.line_ids:
                if line.purchase_order_line_id.order_id != bill.purchase_order_id:
                    raise ValidationError(_("Small-bill lines must belong to the selected purchase order."))
            purchase_lines = bill.line_ids.purchase_order_line_id
            existing_lines = self.env["cc.textile.purchase.small.bill.line"].search([
                ("purchase_order_line_id", "in", purchase_lines.ids),
                ("small_bill_id.state", "=", "confirmed"),
                ("small_bill_id", "not in", bill.ids),
            ])
            for purchase_line in purchase_lines:
                total_small_bill_amount = sum(
                    (existing_lines | bill.line_ids).filtered(
                        lambda line: line.purchase_order_line_id == purchase_line
                    ).mapped("small_bill_amount")
                )
                if float_compare(
                    total_small_bill_amount,
                    purchase_line._cc_textile_get_original_subtotal(),
                    precision_rounding=purchase_line.currency_id.rounding,
                ) > 0:
                    raise ValidationError(_(
                        "Small-bill amount for %(line)s cannot exceed the purchase order line total.",
                        line=purchase_line.display_name,
                    ))

    def _sync_purchase_order_line_amounts(self, purchase_lines=None):
        if purchase_lines is None:
            purchase_lines = self.line_ids.purchase_order_line_id
        for purchase_line in purchase_lines:
            active_lines = purchase_line.cc_textile_small_bill_line_ids.filtered(
                lambda line: line.small_bill_id.state == "confirmed"
            )
            if active_lines:
                original_amount = max(active_lines.mapped("original_amount"))
                small_bill_amount = sum(active_lines.mapped("small_bill_amount"))
                booked_amount = original_amount - small_bill_amount
            elif purchase_line.order_id.cc_textile_full_cash:
                # Full-cash orders keep the 100% split even while no bill is
                # active (e.g. after a cancellation, before re-billing).
                continue
            else:
                own_lines = self.line_ids.filtered(lambda line: line.purchase_order_line_id == purchase_line)
                original_amount = max(own_lines.mapped("original_amount")) if own_lines else purchase_line.price_subtotal
                booked_amount = original_amount
            purchase_line._cc_textile_set_booked_subtotal(booked_amount)
        for order in (purchase_lines.order_id | self.purchase_order_id):
            if order.cc_textile_full_cash:
                continue
            active_lines = order.cc_textile_purchase_small_bill_ids.filtered(
                lambda bill: bill.state == "confirmed"
            ).line_ids.filtered(
                lambda line: not float_is_zero(line.original_amount, precision_rounding=line.currency_id.rounding)
            )
            if active_lines:
                discount = max(active_lines.mapped(lambda line: line.small_bill_amount / line.original_amount * 100.0))
            else:
                discount = 0.0
            order.with_context(
                cc_textile_allow_purchase_small_bill_discount_sync=True,
                cc_textile_skip_purchase_small_bill_sync=True,
            ).cc_textile_small_bill_discount = discount


class CcTextilePurchaseSmallBillLine(models.Model):
    _name = "cc.textile.purchase.small.bill.line"
    _description = "Purchase Small Bill Line"
    _order = "id"

    small_bill_id = fields.Many2one("cc.textile.purchase.small.bill", required=True, ondelete="cascade")
    company_id = fields.Many2one(related="small_bill_id.company_id", store=True, readonly=True, index=True)
    purchase_order_id = fields.Many2one(related="small_bill_id.purchase_order_id", store=True, readonly=True)
    purchase_order_line_id = fields.Many2one(
        "purchase.order.line", string="Purchase Order Line", required=True, ondelete="restrict"
    )
    product_id = fields.Many2one(related="purchase_order_line_id.product_id", store=True, readonly=True)
    product_qty = fields.Float(related="purchase_order_line_id.product_qty", string="Quantity", readonly=True)
    currency_id = fields.Many2one(related="small_bill_id.currency_id", store=True, readonly=True)
    original_amount = fields.Monetary(required=True, currency_field="currency_id")
    billed_amount = fields.Monetary(required=True, currency_field="currency_id")
    small_bill_amount = fields.Monetary(required=True, currency_field="currency_id")

    @api.model_create_multi
    def create(self, vals_list):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        return super().create(vals_list)

    def _check_can_change_lines(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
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

    @api.constrains("small_bill_id", "purchase_order_line_id")
    def _check_purchase_order_line_matches_bill(self):
        for line in self:
            if line.purchase_order_line_id.order_id != line.small_bill_id.purchase_order_id:
                raise ValidationError(_("Small-bill lines must belong to the selected purchase order."))

    @api.constrains("small_bill_amount", "purchase_order_line_id")
    def _check_confirmed_line_cap(self):
        confirmed_bills = self.mapped("small_bill_id").filtered(lambda bill: bill.state == "confirmed")
        confirmed_bills._check_confirmable_line_amounts()
