from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class CCTextileTrialGrantWizard(models.TransientModel):
    _name = "cc.textile.trial.grant.wizard"
    _description = "Grant Trial Shop Access"

    partner_id = fields.Many2one(
        "res.partner",
        string="Customer",
        required=True,
        readonly=True,
        default=lambda self: self.env.context.get("active_id"),
    )
    customer_type_id = fields.Many2one(
        "cc.textile.customer.type",
        string="Customer Type",
        required=True,
        default=lambda self: self._default_customer_type(),
        help="Decides which products the customer sees and at which prices "
        "during the trial. Without one the shop shows nothing.",
    )
    duration_minutes = fields.Integer(
        string="Duration (minutes)",
        required=True,
        default=lambda self: self.env["res.partner"]._cc_textile_trial_duration_minutes(),
    )
    notify_whatsapp = fields.Boolean(
        string="Notify on WhatsApp",
        default=True,
        help="Send the customer the shop link and when their preview ends.",
    )
    expires_at = fields.Datetime(
        string="Access Ends",
        compute="_compute_expires_at",
        help="Shown in your timezone.",
    )
    blocking_reason = fields.Char(compute="_compute_blocking_reason")

    @api.model
    def _default_customer_type(self):
        """Prefer the type the customer's own declared business type maps to."""
        partner = self.env["res.partner"].browse(self.env.context.get("active_id", []))
        if partner.exists():
            declared = partner._cc_textile_customer_type_from_business_type()
            if declared:
                return declared
        return self.env["res.partner"]._cc_textile_trial_default_customer_type()

    @api.depends("duration_minutes")
    def _compute_expires_at(self):
        now = fields.Datetime.now()
        for wizard in self:
            minutes = max(wizard.duration_minutes or 0, 0)
            wizard.expires_at = now + timedelta(minutes=minutes) if minutes else False

    @api.depends("partner_id")
    def _compute_blocking_reason(self):
        for wizard in self:
            partner = wizard.partner_id
            wizard.blocking_reason = (
                partner.cc_textile_trial_blocking_reason() if partner else ""
            )

    def action_confirm(self):
        self.ensure_one()
        if self.duration_minutes <= 0:
            raise UserError(_("Enter a trial duration of at least one minute."))
        self.partner_id.cc_textile_grant_trial(
            customer_type=self.customer_type_id,
            minutes=self.duration_minutes,
            notify=self.notify_whatsapp,
        )
        return {"type": "ir.actions.act_window_close"}
