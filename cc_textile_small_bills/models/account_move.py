from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tools import float_is_zero


class AccountMove(models.Model):
    _inherit = "account.move"

    cc_textile_small_invoice_ids = fields.One2many(
        "cc.textile.small.invoice",
        "account_move_id",
        string="Small Invoice Records",
        copy=False,
    )
    cc_textile_small_invoice_count = fields.Integer(
        compute="_compute_cc_textile_small_invoice_info",
        string="Small Invoices",
        compute_sudo=True,
        store=True,
    )
    cc_textile_small_invoice_payment_state = fields.Selection(
        [
            ("not_paid", "Not Paid"),
            ("partial", "Partially Paid"),
            ("paid", "Paid"),
        ],
        compute="_compute_cc_textile_small_invoice_info",
        string="Small Bill Paid",
        compute_sudo=True,
        store=True,
    )

    cc_textile_small_invoice_ref = fields.Char(
        compute="_compute_cc_textile_small_invoice_ref",
        string="Small Bill Invoice Ref",
        store=True,
        help="Reference number(s) of the small bill invoice(s) linked to this invoice.",
    )

    @api.depends(
        "cc_textile_small_invoice_ids.state",
        "cc_textile_small_invoice_ids.payment_state",
    )
    def _compute_cc_textile_small_invoice_info(self):
        for move in self:
            invoices = move.cc_textile_small_invoice_ids.filtered(lambda invoice: invoice.state in ("confirmed", "done"))
            move.cc_textile_small_invoice_count = len(invoices)
            move.cc_textile_small_invoice_payment_state = invoices[:1].payment_state if invoices else False

    @api.depends(
        "cc_textile_small_invoice_ids.name",
        "cc_textile_small_invoice_ids.state",
    )
    def _compute_cc_textile_small_invoice_ref(self):
        for move in self:
            invoices = move.cc_textile_small_invoice_ids.filtered(
                lambda invoice: invoice.state in ("confirmed", "done")
            )
            move.cc_textile_small_invoice_ref = ", ".join(invoices.mapped("name")) or False

    def action_cc_textile_view_small_invoices(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_small_bills.action_small_invoices")
        small_invoices = self.cc_textile_small_invoice_ids.filtered(lambda invoice: invoice.state in ("confirmed", "done"))
        if len(small_invoices) == 1:
            action["res_id"] = small_invoices.id
            action["view_mode"] = "form"
            action["views"] = [(False, "form")]
            action.pop("domain", None)
        else:
            action["domain"] = [("id", "in", small_invoices.ids)]
        action["context"] = {
            "default_account_move_id": self.id,
            "default_sale_order_id": small_invoices[:1].sale_order_id.id,
        }
        return action

    def _cc_textile_create_small_invoices(self):
        SmallInvoice = self.env["cc.textile.small.invoice"]
        for move in self.filtered(lambda row: row.move_type == "out_invoice"):
            move_invoice_lines = move.line_ids.filtered(
                lambda line: line.sale_line_ids and line.display_type in (False, "product")
            )
            sale_orders = move_invoice_lines.sale_line_ids.order_id
            if not self.env["res.config.settings"]._cc_textile_small_bills_enabled():
                has_small_bill_values = any(
                    order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
                    or any(order.order_line.mapped("cc_textile_small_bill_amount"))
                    for order in sale_orders
                )
                if has_small_bill_values:
                    raise UserError(_("Enable the Small Bills Register access right on your user before creating small bill invoices."))
                continue
            for order in sale_orders:
                if SmallInvoice.search_count([("account_move_id", "=", move.id), ("sale_order_id", "=", order.id)]):
                    continue
                small_bill = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")[:1]
                if not small_bill:
                    continue
                line_commands = []
                invoice_lines = move_invoice_lines.filtered(
                    lambda line: line.display_type in (False, "product") and order in line.sale_line_ids.order_id
                )
                for invoice_line in invoice_lines:
                    small_bill_amount = invoice_line.cc_textile_small_bill_amount
                    if float_is_zero(small_bill_amount, precision_rounding=invoice_line.currency_id.rounding):
                        continue
                    sale_line = invoice_line.sale_line_ids.filtered(lambda line: line.order_id == order)[:1]
                    line_commands.append(Command.create({
                        "sequence": invoice_line.sequence,
                        "account_move_line_id": invoice_line.id,
                        "sale_order_line_id": sale_line.id,
                        "product_id": invoice_line.product_id.id,
                        "name": invoice_line.name,
                        "product_uom_id": invoice_line.product_uom_id.id,
                        "quantity": invoice_line.quantity,
                        "price_unit": invoice_line.price_unit,
                        "discount": invoice_line.discount,
                        "billed_amount": invoice_line.price_subtotal,
                        "small_bill_amount": small_bill_amount,
                    }))
                if line_commands:
                    SmallInvoice.with_context(cc_textile_create_small_invoice=True).create({
                        "account_move_id": move.id,
                        "sale_order_id": order.id,
                        "small_bill_id": small_bill.id,
                        "line_ids": line_commands,
                    })


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    cc_textile_small_bill_amount = fields.Monetary(
        string="Small Bill Amount",
        currency_field="currency_id",
        readonly=True,
        copy=False,
    )
