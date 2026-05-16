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
        return request.render("cc_textile_license_guard.license_expired_page", {
            "message": message,
            "contact": contact,
            "expiry": expiry,
        })

    @http.route(
        "/cc_textile/license/status",
        type="jsonrpc",
        auth="user",
        readonly=True,
    )
    def license_status(self):
        return request.env["cc.textile.license.guard"].sudo().get_warning_status()
