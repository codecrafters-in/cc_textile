from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_license_enforcement_enabled = fields.Boolean(
        string="Enable License Enforcement",
        config_parameter="cc_textile_license_guard.enforcement_enabled",
        default=True,
    )
    cc_textile_license_internal_user_limit = fields.Integer(
        string="Internal User Limit",
        config_parameter="cc_textile_license_guard.internal_user_limit",
        default=10,
    )
    cc_textile_license_expiry_date = fields.Datetime(
        string="Expiry Date",
        config_parameter="cc_textile_license_guard.expiry_date",
    )
    cc_textile_license_expired_message = fields.Char(
        string="Expired Page Message",
        config_parameter="cc_textile_license_guard.expired_message",
        default="This Odoo instance has expired. Please contact CodeCrafters to renew your access.",
    )
    cc_textile_license_contact_details = fields.Char(
        string="Renewal Contact",
        config_parameter="cc_textile_license_guard.contact_details",
        default="support@codecrafters.in",
    )

