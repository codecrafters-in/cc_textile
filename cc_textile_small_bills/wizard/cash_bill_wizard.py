from odoo import _, api, fields, models


class CcTextileCashBillWizard(models.TransientModel):
    _name = "cc.textile.cash.bill.wizard"
    _description = "Create Cash Bill"

    sale_order_id = fields.Many2one("sale.order", string="Sale Order", required=True, readonly=True)
    partner_id = fields.Many2one(related="sale_order_id.partner_id", readonly=True)
    currency_id = fields.Many2one(related="sale_order_id.currency_id", readonly=True)
    total_amount = fields.Monetary(
        compute="_compute_total_amount",
        currency_field="currency_id",
        string="Cash Bill Amount",
    )
    invoice_date = fields.Date(
        string="Bill Date",
        default=fields.Date.context_today,
        required=True,
    )
    has_pending_delivery = fields.Boolean(compute="_compute_has_pending_delivery")
    lr_no = fields.Char(string="LR No")
    transport_partner_name = fields.Char(string="Transport Partner Name")
    package_count = fields.Integer(string="No of Packages")
    total_set = fields.Integer(string="Total Set")

    @api.depends("sale_order_id.order_line.cc_textile_small_bill_amount")
    def _compute_total_amount(self):
        for wizard in self:
            wizard.total_amount = sum(
                wizard.sale_order_id._cc_textile_get_small_bill_sale_lines().mapped(
                    "cc_textile_small_bill_amount"
                )
            )

    @api.depends("sale_order_id.picking_ids.state")
    def _compute_has_pending_delivery(self):
        for wizard in self:
            wizard.has_pending_delivery = bool(
                wizard.sale_order_id and wizard.sale_order_id._cc_textile_cash_deliveries_to_validate()
            )

    def action_confirm(self):
        self.ensure_one()
        cash_invoice = self.sale_order_id._cc_textile_create_cash_bill(
            invoice_date=self.invoice_date,
            lr_no=self.lr_no,
            transport_partner_name=self.transport_partner_name,
            package_count=self.package_count,
            total_set=self.total_set,
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Cash Bill"),
            "res_model": "cc.textile.small.invoice",
            "res_id": cash_invoice.id,
            "view_mode": "form",
        }
