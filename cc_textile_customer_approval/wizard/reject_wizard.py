from odoo import fields, models


class CCTextileRejectWizard(models.TransientModel):
    _name = "cc.textile.reject.wizard"
    _description = "Reject B2B Customer"

    reason = fields.Text(
        string="Rejection Reason",
        help="Shared with the customer (e.g. on WhatsApp). Leave empty to send a "
        "generic message asking them to contact you.",
    )

    def action_confirm(self):
        self.ensure_one()
        partners = self.env["res.partner"].browse(self.env.context.get("active_ids", []))
        partners.action_cc_textile_reject(reason=self.reason or False)
        return {"type": "ir.actions.act_window_close"}
