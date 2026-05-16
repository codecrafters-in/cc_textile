import werkzeug.exceptions

from odoo import models, _
from odoo.exceptions import UserError
from odoo.http import request


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _cc_textile_license_guard_whitelisted_path(cls, path):
        prefixes = (
            "/cc_textile/license/expired",
            "/cc_textile/license/status",
            "/web/login",
            "/web/session/authenticate",
            "/web/session/logout",
            "/web/assets",
            "/web/static",
            "/web/content",
            "/favicon.ico",
        )
        return any(path.startswith(prefix) for prefix in prefixes)

    @classmethod
    def _cc_textile_license_guard_should_check_request(cls, endpoint):
        path = request.httprequest.path
        if cls._cc_textile_license_guard_whitelisted_path(path):
            return False
        if endpoint.routing.get("auth") == "none":
            return False
        guard = request.env["cc.textile.license.guard"].sudo()
        if not guard._is_expired():
            return False
        return True

    @classmethod
    def _pre_dispatch(cls, rule, args):
        super()._pre_dispatch(rule, args)
        if not cls._cc_textile_license_guard_should_check_request(rule.endpoint):
            return

        if rule.endpoint.routing.get("type") == "jsonrpc":
            raise UserError(_("This Odoo instance has expired. Please contact CodeCrafters to renew access."))

        werkzeug.exceptions.abort(
            request.redirect("/cc_textile/license/expired", code=302, local=True)
        )
