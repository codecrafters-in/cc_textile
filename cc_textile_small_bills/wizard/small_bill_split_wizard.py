from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_compare, float_is_zero


class CcTextileSmallBillSplitWizard(models.TransientModel):
    _name = "cc.textile.small.bill.split.wizard"
    _description = "Small Bill Split Wizard"

    sale_order_id = fields.Many2one("sale.order", required=True, readonly=True)
    currency_id = fields.Many2one(related="sale_order_id.currency_id", readonly=True)
    line_ids = fields.One2many(
        "cc.textile.small.bill.split.wizard.line",
        "wizard_id",
        string="Lines",
    )
    total_original_amount = fields.Monetary(
        compute="_compute_totals",
        currency_field="currency_id",
        string="Original Total",
    )
    total_billed_amount = fields.Monetary(
        compute="_compute_totals",
        currency_field="currency_id",
        string="Billed Total",
    )
    total_small_bill_amount = fields.Monetary(
        compute="_compute_totals",
        currency_field="currency_id",
        string="Small Bills Total",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        order_id = values.get("sale_order_id") or self.env.context.get("default_sale_order_id")
        if not order_id:
            return values
        order = self.env["sale.order"].browse(order_id).exists()
        if not order:
            return values
        values["sale_order_id"] = order.id
        values["line_ids"] = [
            Command.create({
                "sale_order_line_id": line.id,
                "original_amount": line._cc_textile_get_original_subtotal(),
                "billed_amount": line.cc_textile_billed_amount,
            })
            for line in order.order_line
            if not line.display_type and not line.is_downpayment
        ]
        return values

    @api.depends("line_ids.original_amount", "line_ids.billed_amount", "line_ids.small_bill_amount")
    def _compute_totals(self):
        for wizard in self:
            wizard.total_original_amount = sum(wizard.line_ids.mapped("original_amount"))
            wizard.total_billed_amount = sum(wizard.line_ids.mapped("billed_amount"))
            wizard.total_small_bill_amount = sum(wizard.line_ids.mapped("small_bill_amount"))

    def _check_can_confirm(self):
        self.ensure_one()
        if self.sale_order_id._cc_textile_has_invoice():
            raise UserError(_("You cannot create small bills after an invoice exists."))
        if self.sale_order_id.state not in ("sale", "done"):
            raise UserError(_("Confirm the sale order before creating small bills."))
        active_bills = self.sale_order_id.cc_textile_small_bill_ids.filtered(lambda bill: bill.state != "cancelled")
        if active_bills.filtered(lambda bill: bill.payment_ids or bill.state == "done"):
            raise UserError(_("Cancel or review existing paid/done small bills before creating a new split."))

    def action_confirm(self):
        self.ensure_one()
        self._check_can_confirm()
        small_bill_lines = self.line_ids.filtered(lambda line: not float_is_zero(
            line.small_bill_amount,
            precision_rounding=line.currency_id.rounding,
        ))
        if not small_bill_lines:
            raise UserError(_("Enter a small-bill amount on at least one line."))

        active_bills = self.sale_order_id.cc_textile_small_bill_ids.filtered(lambda bill: bill.state != "cancelled")
        active_bills.write({"state": "cancelled"})

        bill = self.env["cc.textile.small.bill"].create({
            "sale_order_id": self.sale_order_id.id,
            "line_ids": [
                Command.create({
                    "sale_order_line_id": line.sale_order_line_id.id,
                    "original_amount": line.original_amount,
                    "billed_amount": line.billed_amount,
                    "small_bill_amount": line.small_bill_amount,
                })
                for line in small_bill_lines
            ],
        })
        bill.action_confirm()
        return {
            "type": "ir.actions.act_window",
            "res_model": "cc.textile.small.bill",
            "res_id": bill.id,
            "view_mode": "form",
        }


class CcTextileSmallBillSplitWizardLine(models.TransientModel):
    _name = "cc.textile.small.bill.split.wizard.line"
    _description = "Small Bill Split Wizard Line"

    wizard_id = fields.Many2one("cc.textile.small.bill.split.wizard", required=True, ondelete="cascade")
    sale_order_line_id = fields.Many2one("sale.order.line", required=True, readonly=True)
    product_id = fields.Many2one(related="sale_order_line_id.product_id", readonly=True)
    product_uom_qty = fields.Float(related="sale_order_line_id.product_uom_qty", string="Quantity", readonly=True)
    currency_id = fields.Many2one(related="wizard_id.currency_id", readonly=True)
    original_amount = fields.Monetary(required=True, readonly=True, currency_field="currency_id")
    billed_amount = fields.Monetary(required=True, currency_field="currency_id")
    small_bill_amount = fields.Monetary(
        compute="_compute_small_bill_amount",
        currency_field="currency_id",
        string="Small Bills Amount",
    )

    @api.depends("original_amount", "billed_amount")
    def _compute_small_bill_amount(self):
        for line in self:
            line.small_bill_amount = line.original_amount - line.billed_amount

    @api.onchange("billed_amount")
    def _onchange_billed_amount(self):
        for line in self:
            if not line.currency_id:
                continue
            rounding = line.currency_id.rounding
            if float_compare(line.billed_amount, 0.0, precision_rounding=rounding) < 0:
                line.billed_amount = 0.0
            if float_compare(line.billed_amount, line.original_amount, precision_rounding=rounding) > 0:
                line.billed_amount = line.original_amount

    @api.constrains("billed_amount", "original_amount")
    def _check_billed_amount(self):
        for line in self:
            if not line.currency_id:
                continue
            rounding = line.currency_id.rounding
            if float_compare(line.billed_amount, 0.0, precision_rounding=rounding) < 0:
                raise ValidationError(_("Billed amount cannot be negative."))
            if float_compare(line.billed_amount, line.original_amount, precision_rounding=rounding) > 0:
                raise ValidationError(_("Billed amount cannot be greater than the original line amount."))
