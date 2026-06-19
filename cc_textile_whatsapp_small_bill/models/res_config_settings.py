from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_stmt_followup_enabled = fields.Boolean(
        string="Auto WhatsApp Statement Follow-up",
        config_parameter="cc_textile_stmt_followup.enabled",
    )
    cc_textile_stmt_followup_grace_days = fields.Integer(
        string="Days after due before first reminder",
        config_parameter="cc_textile_stmt_followup.grace_days",
        default=7,
    )
    cc_textile_stmt_followup_repeat_days = fields.Integer(
        string="Repeat every (days)",
        config_parameter="cc_textile_stmt_followup.repeat_days",
        default=7,
    )
