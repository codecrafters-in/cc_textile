"""1.1: brand / look / home widgets move onto cc.textile.mobile.app."""

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    ICP = env["ir.config_parameter"]
    App = env["cc.textile.mobile.app"]
    for website in env["website"].search([]):
        app = App._get_app(website)
        vals = {}
        color = (ICP.get_param("cc_textile_mobile_shop.brand_color") or "").strip().upper()
        if color and len(color) == 7 and color.startswith("#"):
            from odoo.addons.cc_textile_mobile_shop.models.mobile_app import PRESET_COLORS
            preset = next((key for key, value in PRESET_COLORS.items() if value.upper() == color), "custom")
            vals.update(accent_color=color, theme_preset=preset)
        whatsapp = ICP.get_param("cc_textile_mobile_shop.support_whatsapp")
        if whatsapp:
            vals["support_whatsapp"] = whatsapp
        if vals:
            app.write(vals)
        env["cc.textile.mobile.section"].with_context(active_test=False).search([
            ("app_id", "=", False), ("website_id", "in", [False, website.id]),
        ]).write({"app_id": app.id})
