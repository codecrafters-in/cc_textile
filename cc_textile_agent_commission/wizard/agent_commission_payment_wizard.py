from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class CcTextileAgentCommissionPaymentWizard(models.TransientModel):
    _name = "cc.textile.agent.commission.payment.wizard"
    _description = "Register Agent Commission Payment"

    payout_id = fields.Many2one("cc.textile.agent.commission.payout", required=True, readonly=True)
    currency_id = fields.Many2one(related="payout_id.currency_id", readonly=True)
    balance_amount = fields.Monetary(related="payout_id.balance_amount", currency_field="currency_id", readonly=True)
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
    note = fields.Text()

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        payout = self.env["cc.textile.agent.commission.payout"].browse(
            self.env.context.get("default_payout_id")
        )
        if payout:
            values.setdefault("amount", payout.balance_amount)
        return values

    @api.constrains("amount")
    def _check_amount(self):
        for wizard in self:
            if float_compare(wizard.amount, 0.0, precision_rounding=wizard.currency_id.rounding) <= 0:
                raise ValidationError(_("Payment amount must be greater than zero."))
            if float_compare(wizard.amount, wizard.balance_amount, precision_rounding=wizard.currency_id.rounding) > 0:
                raise ValidationError(_("Payment amount cannot exceed the payout balance."))

    def action_register_payment(self):
        self.ensure_one()
        self.payout_id._register_payment({
            "date": self.date,
            "method": self.method,
            "amount": self.amount,
            "reference": self.reference,
            "note": self.note,
        })
        return {"type": "ir.actions.act_window_close"}
