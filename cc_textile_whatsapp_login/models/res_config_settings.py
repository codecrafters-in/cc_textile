from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_whatsapp_login_enabled = fields.Boolean(
        string="Enable WhatsApp Login",
        default=True,
        config_parameter="cc_textile_whatsapp_login.enabled",
    )
    cc_textile_whatsapp_default_country_code = fields.Char(
        string="Default Country Code",
        default="+91",
        config_parameter="cc_textile_whatsapp_login.default_country_code",
    )
    cc_textile_whatsapp_otp_validity_minutes = fields.Integer(
        string="OTP Validity (minutes)",
        default=5,
        config_parameter="cc_textile_whatsapp_login.otp_validity_minutes",
    )
    cc_textile_whatsapp_resend_cooldown_seconds = fields.Integer(
        string="Resend Cooldown (seconds)",
        default=60,
        config_parameter="cc_textile_whatsapp_login.resend_cooldown_seconds",
    )
    cc_textile_whatsapp_max_attempts = fields.Integer(
        string="Max OTP Attempts",
        default=5,
        config_parameter="cc_textile_whatsapp_login.max_attempts",
    )
    cc_textile_whatsapp_auto_create_portal = fields.Boolean(
        string="Auto-create Portal Customers",
        default=True,
        config_parameter="cc_textile_whatsapp_login.auto_create_portal",
    )
    cc_textile_whatsapp_allow_internal = fields.Boolean(
        string="Allow staff/internal users",
        default=False,
        config_parameter="cc_textile_whatsapp_login.allow_internal",
        help="Let internal/staff users (including admin) log in on the website "
             "with WhatsApp OTP too. WARNING: this is a weaker factor for a "
             "privileged account and bypasses 2FA. Leave off unless you accept "
             "that risk.",
    )
