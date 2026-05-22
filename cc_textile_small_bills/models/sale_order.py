from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero


class SaleOrder(models.Model):
    _inherit = "sale.order"

    cc_textile_small_bill_ids = fields.One2many(
        "cc.textile.small.bill",
        "sale_order_id",
        string="Small Bill Records",
        copy=False,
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
    cc_textile_small_bill_paid_amount = fields.Monetary(
        compute="_compute_cc_textile_small_bill_totals",
        string="Small Bills Paid",
        currency_field="currency_id",
        store=True,
    )
    cc_textile_small_bill_payment_state = fields.Selection(
        [
            ("none", "No Small Bill"),
            ("not_paid", "Not Paid"),
            ("partial", "Partially Paid"),
            ("paid", "Paid"),
        ],
        compute="_compute_cc_textile_small_bill_totals",
        string="Small Bill Payment",
        store=True,
    )
    cc_textile_invoice_payment_state = fields.Selection(
        [
            ("no_invoice", "No Invoice"),
            ("not_paid", "Not Paid"),
            ("in_payment", "In Payment"),
            ("paid", "Paid"),
            ("partial", "Partially Paid"),
            ("reversed", "Reversed"),
            ("blocked", "Blocked"),
            ("invoicing_legacy", "Invoicing App Legacy"),
        ],
        compute="_compute_cc_textile_invoice_payment_state",
        string="Invoice Payment",
        store=True,
    )
    cc_textile_has_active_invoice = fields.Boolean(
        compute="_compute_cc_textile_has_active_invoice",
        string="Has Active Invoice",
    )

    @api.depends(
        "cc_textile_small_bill_ids.state",
        "cc_textile_small_bill_ids.total_amount",
        "cc_textile_small_bill_ids.paid_amount",
    )
    def _compute_cc_textile_small_bill_totals(self):
        for order in self:
            bills = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state in ("confirmed", "done"))
            total = sum(bills.mapped("total_amount"))
            paid = sum(bills.mapped("paid_amount"))
            order.cc_textile_small_bill_count = len(bills)
            order.cc_textile_has_small_bill = bool(bills)
            order.cc_textile_small_bill_total = total
            order.cc_textile_small_bill_paid_amount = paid
            if not bills:
                order.cc_textile_small_bill_payment_state = "none"
            elif float_is_zero(paid, precision_rounding=order.currency_id.rounding):
                order.cc_textile_small_bill_payment_state = "not_paid"
            elif float_compare(paid, total, precision_rounding=order.currency_id.rounding) >= 0:
                order.cc_textile_small_bill_payment_state = "paid"
            else:
                order.cc_textile_small_bill_payment_state = "partial"

    @api.depends("invoice_ids.state", "invoice_ids.payment_state")
    def _compute_cc_textile_invoice_payment_state(self):
        for order in self:
            invoices = order.invoice_ids.filtered(lambda move: move.move_type == "out_invoice" and move.state != "cancel")
            posted_invoices = invoices.filtered(lambda move: move.state == "posted")
            if not invoices:
                order.cc_textile_invoice_payment_state = "no_invoice"
            elif posted_invoices and all(move.payment_state == "paid" for move in posted_invoices):
                order.cc_textile_invoice_payment_state = "paid"
            elif any(move.payment_state == "partial" for move in posted_invoices):
                order.cc_textile_invoice_payment_state = "partial"
            elif posted_invoices:
                order.cc_textile_invoice_payment_state = posted_invoices[:1].payment_state or "not_paid"
            else:
                order.cc_textile_invoice_payment_state = "not_paid"

    @api.depends("invoice_ids.state")
    def _compute_cc_textile_has_active_invoice(self):
        for order in self:
            order.cc_textile_has_active_invoice = bool(order.invoice_ids.filtered(lambda move: move.state != "cancel"))

    def _cc_textile_small_bills_enabled(self):
        value = self.env["ir.config_parameter"].sudo().get_param("cc_textile_small_bills.enabled")
        return value in (True, "True", "true", "1", "yes")

    def _cc_textile_has_invoice(self):
        self.ensure_one()
        return self.cc_textile_has_active_invoice

    def action_cc_textile_open_small_bill_wizard(self):
        self.ensure_one()
        if not self._cc_textile_small_bills_enabled():
            raise UserError(_("Enable Small Bills Register from Sales settings before creating small bills."))
        if self.state not in ("sale", "done"):
            raise UserError(_("Confirm the sale order before creating small bills."))
        if self._cc_textile_has_invoice():
            raise UserError(_("You cannot create small bills after an invoice exists."))
        if not self.order_line.filtered(lambda line: not line.display_type and not line.is_downpayment):
            raise UserError(_("There are no sale order lines to split."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Small Bills"),
            "res_model": "cc.textile.small.bill.split.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_sale_order_id": self.id,
                "dialog_size": "large",
            },
        }

    def action_cc_textile_view_small_bills(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_small_bills.action_small_bills")
        action["domain"] = [("sale_order_id", "=", self.id)]
        action["context"] = {"default_sale_order_id": self.id}
        return action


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
    cc_textile_billed_amount = fields.Monetary(
        compute="_compute_cc_textile_small_bill_amounts",
        string="Billed Amount",
        currency_field="currency_id",
        store=True,
    )

    @api.depends(
        "price_subtotal",
        "cc_textile_small_bill_line_ids.original_amount",
        "cc_textile_small_bill_line_ids.small_bill_amount",
        "cc_textile_small_bill_line_ids.small_bill_id.state",
    )
    def _compute_cc_textile_small_bill_amounts(self):
        for line in self:
            small_bill_amount = sum(
                line.cc_textile_small_bill_line_ids.filtered(
                    lambda bill_line: bill_line.small_bill_id.state in ("confirmed", "done")
                ).mapped("small_bill_amount")
            )
            line.cc_textile_small_bill_amount = small_bill_amount
            line.cc_textile_billed_amount = line.price_subtotal

    def _cc_textile_get_original_subtotal(self):
        self.ensure_one()
        active_lines = self.cc_textile_small_bill_line_ids.filtered(
            lambda bill_line: bill_line.small_bill_id.state in ("confirmed", "done")
        )
        if active_lines:
            return max(active_lines.mapped("original_amount"))
        return self.price_subtotal

    def _cc_textile_set_booked_subtotal(self, booked_subtotal):
        self.ensure_one()
        rounding = self.currency_id.rounding
        booked_subtotal = max(booked_subtotal, 0.0)
        if float_is_zero(self.price_subtotal, precision_rounding=rounding):
            price_unit = booked_subtotal / self.product_uom_qty if self.product_uom_qty else 0.0
            self.write({"price_unit": price_unit, "technical_price_unit": price_unit, "discount": 0.0})
            return
        price_unit = self.price_unit * booked_subtotal / self.price_subtotal
        self.write({"price_unit": price_unit, "technical_price_unit": price_unit})

    @api.depends('state', 'product_uom_qty', 'qty_delivered', 'qty_to_invoice', 'qty_invoiced', 'cc_textile_billed_amount')
    def _compute_invoice_status(self):
        super()._compute_invoice_status()
        for line in self:
            if (
                line.state in ("sale", "done")
                and line.cc_textile_small_bill_amount
                and float_is_zero(line.cc_textile_billed_amount, precision_rounding=line.currency_id.rounding)
            ):
                line.invoice_status = "invoiced"
