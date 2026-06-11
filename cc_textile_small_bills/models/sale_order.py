from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_is_zero


class SaleOrder(models.Model):
    _inherit = "sale.order"

    cc_textile_small_bill_ids = fields.One2many(
        "cc.textile.small.bill",
        "sale_order_id",
        string="Small Bill Records",
        copy=False,
    )
    cc_textile_small_bill_discount = fields.Float(
        string="Small Bill Discount (%)",
        copy=False,
        help="Discount percentage moved into the non-accounting small-bill register.",
    )
    cc_textile_small_bill_count = fields.Integer(
        compute="_compute_cc_textile_small_bill_totals",
        string="Small Bills",
        store=True,
    )
    cc_textile_has_small_bill = fields.Boolean(
        compute="_compute_cc_textile_small_bill_totals",
        string="Has Small Bill",
        store=True,
    )
    cc_textile_small_bill_total = fields.Monetary(
        compute="_compute_cc_textile_small_bill_totals",
        string="Small Bills Total",
        currency_field="currency_id",
        store=True,
    )
    cc_textile_has_active_invoice = fields.Boolean(
        compute="_compute_cc_textile_has_active_invoice",
        string="Has Active Invoice",
    )
    cc_textile_small_bill_ref = fields.Char(
        compute="_compute_cc_textile_small_bill_ref",
        string="Small Bill Ref",
        store=True,
        help="Reference number(s) of the confirmed small bill(s) linked to this order.",
    )

    @api.depends(
        "cc_textile_small_bill_ids.state",
        "cc_textile_small_bill_ids.total_amount",
    )
    def _compute_cc_textile_small_bill_totals(self):
        for order in self:
            bills = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
            order.cc_textile_small_bill_count = len(bills)
            order.cc_textile_has_small_bill = bool(bills)
            order.cc_textile_small_bill_total = sum(bills.mapped("total_amount"))

    @api.depends(
        "cc_textile_small_bill_ids.name",
        "cc_textile_small_bill_ids.state",
    )
    def _compute_cc_textile_small_bill_ref(self):
        for order in self:
            bills = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
            order.cc_textile_small_bill_ref = ", ".join(bills.mapped("name")) or False

    @api.depends("invoice_ids.state")
    def _compute_cc_textile_has_active_invoice(self):
        for order in self:
            order.cc_textile_has_active_invoice = bool(order.invoice_ids.filtered(lambda move: move.state != "cancel"))

    def _cc_textile_small_bills_enabled(self):
        return self.env["res.config.settings"]._cc_textile_small_bills_enabled()

    def _cc_textile_ensure_small_bills_enabled(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()

    def _cc_textile_has_invoice(self):
        self.ensure_one()
        return self.cc_textile_has_active_invoice

    @api.constrains("cc_textile_small_bill_discount")
    def _check_cc_textile_small_bill_discount(self):
        for order in self:
            if order.cc_textile_small_bill_discount < 0.0 or order.cc_textile_small_bill_discount > 100.0:
                raise ValidationError(_("Small bill discount must be between 0 and 100."))

    @api.onchange("cc_textile_small_bill_discount")
    def _onchange_cc_textile_small_bill_discount(self):
        for order in self:
            order._cc_textile_apply_small_bill_line_discount()

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("cc_textile_small_bill_discount") for vals in vals_list):
            self._cc_textile_ensure_small_bills_enabled()
        orders = super().create(vals_list)
        orders.filtered("cc_textile_small_bill_discount")._cc_textile_apply_small_bill_discount()
        return orders

    def write(self, vals):
        changing_discount = "cc_textile_small_bill_discount" in vals
        if changing_discount and vals.get("cc_textile_small_bill_discount"):
            self._cc_textile_ensure_small_bills_enabled()
        if changing_discount and not self.env.context.get("cc_textile_allow_small_bill_discount_sync"):
            for order in self:
                if order._cc_textile_has_invoice():
                    raise UserError(_("You cannot apply or change a small bill discount after an invoice exists."))
                if order._cc_textile_get_active_small_bills():
                    raise UserError(_("You cannot change a small bill discount after a small bill exists."))
        result = super().write(vals)
        if not self.env.context.get("cc_textile_skip_small_bill_sync") and (
            changing_discount or "order_line" in vals
        ):
            self._cc_textile_apply_small_bill_discount()
        return result

    def _cc_textile_get_small_bill_sale_lines(self):
        self.ensure_one()
        return self.order_line.filtered(lambda line: not line.display_type and not line.is_downpayment)

    def _cc_textile_apply_small_bill_line_discount(self):
        for order in self:
            if order.cc_textile_small_bill_discount:
                order._cc_textile_ensure_small_bills_enabled()
            lines = order._cc_textile_get_small_bill_sale_lines()
            lines.update({"discount": order.cc_textile_small_bill_discount or 0.0})

    def _cc_textile_apply_small_bill_discount(self):
        for order in self:
            percentage = order.cc_textile_small_bill_discount or 0.0
            if percentage and not order._cc_textile_small_bills_enabled():
                raise UserError(_("Enable the Small Bills Register access right on your user before applying a small bill discount."))
            if order._cc_textile_has_invoice():
                raise UserError(_("You cannot apply or change a small bill discount after an invoice exists."))
            if percentage and not order._cc_textile_get_small_bill_sale_lines():
                raise UserError(_("There are no sale order lines to split."))
            order._cc_textile_get_small_bill_sale_lines().with_context(
                cc_textile_skip_small_bill_sync=True
            ).write({"discount": percentage})

    def _cc_textile_get_active_small_bills(self):
        self.ensure_one()
        return self.cc_textile_small_bill_ids.filtered(lambda bill: bill.state in ("draft", "confirmed"))

    def _cc_textile_create_small_bill_from_discount(self):
        for order in self:
            percentage = order.cc_textile_small_bill_discount or 0.0
            if not order._cc_textile_small_bills_enabled():
                if percentage or order._cc_textile_get_active_small_bills():
                    order._cc_textile_ensure_small_bills_enabled()
                continue
            if order._cc_textile_has_invoice():
                continue
            lines = order._cc_textile_get_small_bill_sale_lines()
            if percentage and not lines:
                raise UserError(_("There are no sale order lines to split."))
            if float_is_zero(percentage, precision_digits=2):
                continue

            active_bills = order._cc_textile_get_active_small_bills()
            if active_bills:
                raise UserError(_("Cancel or review existing small bills before creating an invoice."))

            bill_lines = []
            for line in lines:
                values = line._cc_textile_prepare_small_bill_line_values(percentage)
                if not float_is_zero(values["small_bill_amount"], precision_rounding=line.currency_id.rounding):
                    bill_lines.append(Command.create(values))

            if not bill_lines:
                return

            bill = self.env["cc.textile.small.bill"].create({
                "sale_order_id": order.id,
                "line_ids": bill_lines,
            })
            bill.action_confirm()

    def action_cc_textile_view_small_bills(self):
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_small_bills.action_small_bills")
        small_bills = self.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
        if len(small_bills) == 1:
            action["res_id"] = small_bills.id
            action["view_mode"] = "form"
            action["views"] = [(False, "form")]
            action.pop("domain", None)
        else:
            action["domain"] = [("id", "in", small_bills.ids)]
        action["context"] = {"default_sale_order_id": self.id}
        return action

    def _create_invoices(self, grouped=False, final=False, date=None):
        self._cc_textile_create_small_bill_from_discount()
        moves = super()._create_invoices(grouped=grouped, final=final, date=date)
        moves._cc_textile_create_small_invoices()
        return moves


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    cc_textile_small_bill_line_ids = fields.One2many(
        "cc.textile.small.bill.line",
        "sale_order_line_id",
        string="Small Bill Lines",
        copy=False,
    )
    cc_textile_small_bill_amount = fields.Monetary(
        compute="_compute_cc_textile_small_bill_amounts",
        string="Small Bill Amount",
        currency_field="currency_id",
        store=True,
    )

    @api.depends(
        "price_subtotal",
        "price_unit",
        "product_uom_qty",
        "discount",
        "order_id.cc_textile_small_bill_discount",
        "cc_textile_small_bill_line_ids.original_amount",
        "cc_textile_small_bill_line_ids.small_bill_amount",
        "cc_textile_small_bill_line_ids.small_bill_id.state",
    )
    def _compute_cc_textile_small_bill_amounts(self):
        for line in self:
            small_bill_amount = sum(
                line.cc_textile_small_bill_line_ids.filtered(
                    lambda bill_line: bill_line.small_bill_id.state == "confirmed"
                ).mapped("small_bill_amount")
            )
            if (
                not small_bill_amount
                and not line.display_type
                and not line.is_downpayment
                and line.order_id.cc_textile_small_bill_discount
            ):
                values = line._cc_textile_prepare_small_bill_line_values(line.order_id.cc_textile_small_bill_discount)
                small_bill_amount = values["small_bill_amount"]
            line.cc_textile_small_bill_amount = small_bill_amount

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        orders = lines.order_id.filtered("cc_textile_small_bill_discount")
        if orders and not self.env.context.get("cc_textile_skip_small_bill_sync"):
            orders._cc_textile_apply_small_bill_discount()
        return lines

    def write(self, vals):
        if "discount" in vals and not self.env.context.get("cc_textile_allow_small_bill_discount_sync"):
            locked_lines = self.filtered(
                lambda line: line.order_id.cc_textile_small_bill_discount
                and (line.order_id._cc_textile_has_invoice() or line.order_id._cc_textile_get_active_small_bills())
            )
            if locked_lines:
                raise UserError(_("You cannot change a small bill discount after a small bill or invoice exists."))
        result = super().write(vals)
        watched_fields = {"product_id", "product_uom_qty", "price_unit", "discount", "display_type", "is_downpayment"}
        if not self.env.context.get("cc_textile_skip_small_bill_sync") and watched_fields.intersection(vals):
            self.order_id.filtered("cc_textile_small_bill_discount")._cc_textile_apply_small_bill_discount()
        return result

    def _cc_textile_get_original_subtotal(self):
        self.ensure_one()
        active_lines = self.cc_textile_small_bill_line_ids.filtered(
            lambda bill_line: bill_line.small_bill_id.state == "confirmed"
        )
        if active_lines:
            return max(active_lines.mapped("original_amount"))
        if self.discount != 100.0:
            return self.price_subtotal * 100.0 / (100.0 - self.discount)
        return self.price_unit * self.product_uom_qty

    def _cc_textile_prepare_small_bill_line_values(self, discount_percentage=None):
        self.ensure_one()
        percentage = self.discount if discount_percentage is None else discount_percentage
        original_amount = self.currency_id.round(self._cc_textile_get_original_subtotal())
        small_bill_amount = self.currency_id.round(original_amount * (percentage or 0.0) / 100.0)
        billed_amount = original_amount - small_bill_amount
        return {
            "sale_order_line_id": self.id,
            "original_amount": original_amount,
            "billed_amount": billed_amount,
            "small_bill_amount": small_bill_amount,
        }

    def _cc_textile_set_booked_subtotal(self, booked_subtotal):
        self.ensure_one()
        original_amount = self._cc_textile_get_original_subtotal()
        if float_is_zero(original_amount, precision_rounding=self.currency_id.rounding):
            discount = 0.0
        else:
            discount = max(min((original_amount - booked_subtotal) / original_amount * 100.0, 100.0), 0.0)
        self.with_context(
            cc_textile_allow_small_bill_discount_sync=True,
            cc_textile_skip_small_bill_sync=True,
        ).write({"discount": discount})

    def _prepare_invoice_lines_vals_list(self, **optional_values):
        vals_list = super()._prepare_invoice_lines_vals_list(**optional_values)
        for vals in vals_list:
            vals["cc_textile_small_bill_amount"] = self.cc_textile_small_bill_amount
        return vals_list
