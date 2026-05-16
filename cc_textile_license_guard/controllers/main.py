from markupsafe import escape

from odoo import http
from odoo.http import request


class CcTextileLicenseGuardController(http.Controller):
    @http.route(
        "/cc_textile/license/expired",
        type="http",
        auth="public",
        website=False,
        sitemap=False,
        csrf=False,
    )
    def license_expired(self, **_kwargs):
        guard = request.env["cc.textile.license.guard"].sudo()
        message = guard._get_license_param(
            "cc_textile_license_guard.expired_message",
            "This Odoo instance has expired. Please contact CodeCrafters to renew your access.",
        )
        contact = guard._get_license_param(
            "cc_textile_license_guard.contact_details",
            "support@codecrafters.in",
        )
        expiry = guard._get_license_param("cc_textile_license_guard.expiry_date", "")
        html = """
<!doctype html>
<html>
    <head>
        <meta charset="utf-8"/>
        <meta name="viewport" content="width=device-width, initial-scale=1"/>
        <title>Subscription Expired</title>
        <style>
            body { font-family: Arial, sans-serif; margin: 0; background: #f7f7f8; color: #1f2933; }
            main { min-height: 100vh; display: flex; align-items: center; justify-content: center; padding: 32px; }
            section { max-width: 560px; background: #fff; border: 1px solid #dde2e8; border-radius: 8px; padding: 32px; box-shadow: 0 8px 28px rgba(15, 23, 42, 0.08); }
            h1 { margin: 0 0 16px; font-size: 28px; line-height: 1.2; }
            p { margin: 12px 0; font-size: 16px; line-height: 1.5; }
            .meta { color: #52616f; font-size: 14px; }
        </style>
    </head>
    <body>
        <main>
            <section>
                <h1>Subscription Expired</h1>
                <p>%s</p>
                <p><strong>Contact:</strong> %s</p>
                %s
            </section>
        </main>
    </body>
</html>
        """ % (
            escape(message),
            escape(contact),
            "<p class=\"meta\"><strong>Expiry:</strong> %s</p>" % escape(expiry) if expiry else "",
        )
        return request.make_response(html, headers=[("Content-Type", "text/html; charset=utf-8")])

