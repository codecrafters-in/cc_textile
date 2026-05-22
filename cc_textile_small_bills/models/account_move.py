from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    cc_textile_sale_order_ids = fields.Many2many(
        "sale.order",
        compute="_compute_cc_textile_small_bill_info",
        string="Related Sale Orders",
        compute_sudo=True,
        store=True,
    )
    cc_textile_small_bill_ids = fields.Many2many(
        "cc.textile.small.bill",
        compute="_compute_cc_textile_small_bill_info",
        string="Related Small Bills",
        compute_sudo=True,
        store=True,
    )
    cc_textile_small_bill_count = fields.Integer(
        compute="_compute_cc_textile_small_bill_info",
        string="Small Bills",
        compute_sudo=True,
        store=True,
    )
    cc_textile_small_bill_total = fields.Monetary(
        compute="_compute_cc_textile_small_bill_info",
        string="Small Bills Total",
        currency_field="currency_id",
        compute_sudo=True,
        store=True,
    )
    cc_textile_small_bill_paid_amount = fields.Monetary(
        compute="_compute_cc_textile_small_bill_info",
        string="Small Bills Paid",
        currency_field="currency_id",
        compute_sudo=True,
        store=True,
    )
    cc_textile_small_bill_payment_state = fields.Selection(
        [
            ("none", "No Small Bill"),
            ("not_paid", "Not Paid"),
            ("partial", "Partially Paid"),
            ("paid", "Paid"),
        ],
        compute="_compute_cc_textile_small_bill_info",
        string="Small Bill Payment",
        compute_sudo=True,
        store=True,
    )

    @api.depends(
        "line_ids.sale_line_ids.order_id",
        "line_ids.sale_line_ids.order_id.cc_textile_small_bill_ids.state",
        "line_ids.sale_line_ids.order_id.cc_textile_small_bill_ids.total_amount",
        "line_ids.sale_line_ids.order_id.cc_textile_small_bill_ids.paid_amount",
    )
    def _compute_cc_textile_small_bill_info(self):
        for move in self:
            sale_orders = move.line_ids.sale_line_ids.order_id
            small_bills = sale_orders.cc_textile_small_bill_ids.filtered(
                lambda bill: bill.state in ("confirmed", "done")
            )
            total = sum(small_bills.mapped("total_amount"))
            paid = sum(small_bills.mapped("paid_amount"))
            payment_states = set(small_bills.mapped("payment_state"))

            move.cc_textile_sale_order_ids = sale_orders
            move.cc_textile_small_bill_ids = small_bills
            move.cc_textile_small_bill_count = len(small_bills)
            move.cc_textile_small_bill_total = total
            move.cc_textile_small_bill_paid_amount = paid
            if not small_bills:
                move.cc_textile_small_bill_payment_state = "none"
            elif "not_paid" in payment_states:
                move.cc_textile_small_bill_payment_state = "not_paid"
            elif "partial" in payment_states:
                move.cc_textile_small_bill_payment_state = "partial"
            else:
                move.cc_textile_small_bill_payment_state = "paid"

    def action_cc_textile_view_small_bills(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_small_bills.action_small_bills")
        action["domain"] = [("id", "in", self.cc_textile_small_bill_ids.ids)]
        action["context"] = {
            "default_sale_order_id": self.cc_textile_sale_order_ids[:1].id,
            "search_default_active": 1,
        }
        return action
