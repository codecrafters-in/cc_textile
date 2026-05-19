from odoo import fields, models


class WebsiteOrderRejectWizard(models.TransientModel):
    _name = "cc.textile.website.order.reject.wizard"
    _description = "Reject Website Order"

    order_id = fields.Many2one(
        "sale.order",
        string="Website Order",
        required=True,
        readonly=True,
    )
    reason_id = fields.Many2one(
        "cc.textile.website.order.reject.reason",
        string="Reason",
    )
    note = fields.Text(string="Internal Note")

    def action_reject(self):
        self.ensure_one()
        self.order_id._cc_textile_reject_order_now(
            reason=self.reason_id,
            note=self.note,
            send_email=False,
        )
        return {"type": "ir.actions.act_window_close"}

    def action_send_and_reject(self):
        self.ensure_one()
        self.order_id._cc_textile_reject_order_now(
            reason=self.reason_id,
            note=self.note,
            send_email=True,
        )
        return {"type": "ir.actions.act_window_close"}
