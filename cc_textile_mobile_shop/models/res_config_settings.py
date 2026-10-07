from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_mobile_geo_max_age_minutes = fields.Integer(
        string="Location Re-check (minutes)",
        config_parameter="cc_textile_mobile_shop.geo_max_age_minutes",
        default=15,
        help="A fenced customer's last location fix must be newer than this or "
        "shop calls are refused until the app sends a fresh one.",
    )
    cc_textile_mobile_block_mock_location = fields.Boolean(
        string="Refuse Mock Locations",
        config_parameter="cc_textile_mobile_shop.block_mock_location",
        default=True,
        help="Android reports when a fake-GPS app supplied the location.",
    )
    cc_textile_mobile_require_location_for_all = fields.Boolean(
        string="Require Location for Every Customer",
        config_parameter="cc_textile_mobile_shop.require_location_for_all",
        help="Off: only customers in a state with a geo fence must share location.",
    )
    cc_textile_mobile_single_device = fields.Boolean(
        string="One Device per Customer",
        config_parameter="cc_textile_mobile_shop.single_device",
        default=True,
        help="Signing in on a new phone signs the old one out.",
    )
    cc_textile_mobile_session_days = fields.Integer(
        string="Stay Signed In (days)",
        config_parameter="cc_textile_mobile_shop.session_days",
        default=30,
    )
    cc_textile_mobile_brand_color = fields.Char(
        string="App Accent Colour",
        config_parameter="cc_textile_mobile_shop.brand_color",
        default="#E11D48",
    )
    cc_textile_mobile_support_whatsapp = fields.Char(
        string="Support WhatsApp Number",
        config_parameter="cc_textile_mobile_shop.support_whatsapp",
        help="Shown as 'Chat with us' in the app, e.g. +919876543210.",
    )
    cc_textile_mobile_cors_origins = fields.Char(
        string="Browser Testing Origins",
        config_parameter="cc_textile_mobile_shop.cors_origins",
        help="Only for trying the app in a web browser (Expo web preview), e.g. "
        "http://localhost:8081. Leave empty in production: a browser can't block "
        "screenshots and its location is easy to fake. The phone app never needs this.",
    )
