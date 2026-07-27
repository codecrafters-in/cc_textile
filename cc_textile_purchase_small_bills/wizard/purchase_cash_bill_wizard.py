from odoo import _, api, fields, models


class CcTextilePurchaseCashBillWizard(models.TransientModel):
    _name = "cc.textile.purchase.cash.bill.wizard"
    _description = "Create Purchase Cash Bill"

    purchase_order_id = fields.Many2one("purchase.order", string="Purchase Order", required=True, readonly=True)
    partner_id = fields.Many2one(related="purchase_order_id.partner_id", string="Vendor", readonly=True)
    currency_id = fields.Many2one(related="purchase_order_id.currency_id", readonly=True)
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
    has_pending_receipt = fields.Boolean(compute="_compute_has_pending_receipt")
    lr_no = fields.Char(string="LR No")
    vendor_bill_ref = fields.Char(string="Vendor Bill Ref")
    package_count = fields.Integer(string="No of Packages")
    total_set = fields.Integer(string="Total Set")

    @api.depends("purchase_order_id.order_line.cc_textile_small_bill_amount")
    def _compute_total_amount(self):
        for wizard in self:
            wizard.total_amount = sum(
                wizard.purchase_order_id._cc_textile_get_small_bill_purchase_lines().mapped(
                    "cc_textile_small_bill_amount"
                )
            )

    @api.depends("purchase_order_id.picking_ids.state")
    def _compute_has_pending_receipt(self):
        for wizard in self:
            wizard.has_pending_receipt = bool(
                wizard.purchase_order_id and wizard.purchase_order_id._cc_textile_cash_receipts_to_validate()
            )

    def action_confirm(self):
        self.ensure_one()
        cash_invoice = self.purchase_order_id._cc_textile_create_cash_bill(
            invoice_date=self.invoice_date,
            lr_no=self.lr_no,
            vendor_bill_ref=self.vendor_bill_ref,
            package_count=self.package_count,
            total_set=self.total_set,
        )
        return {
            "type": "ir.actions.act_window",
            "name": _("Purchase Cash Bill"),
            "res_model": "cc.textile.purchase.small.invoice",
            "res_id": cash_invoice.id,
            "view_mode": "form",
        }
