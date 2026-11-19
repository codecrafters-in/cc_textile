import json
import logging

from odoo import SUPERUSER_ID, api, http
from odoo.exceptions import AccessDenied, UserError
from odoo.http import request

# ``Registry`` moved to ``odoo.orm.registry`` in Odoo 19; older series keep it
# under ``odoo.modules.registry``. Import whichever is available.
try:  # Odoo <= 18
    from odoo.modules.registry import Registry
except ImportError:  # Odoo 19+
    from odoo.orm.registry import Registry

_logger = logging.getLogger(__name__)


class CCTextileTabletAuth(http.Controller):
    """Public, stateless OTP login endpoints for the Fabtoryx tablet app.

    The app has no API key yet at login time, so these routes are ``auth="none"``
    and open the database named in the JSON body or ``X-Odoo-Database`` header,
    falling back to the one Odoo resolves for this host (single database or
    ``dbfilter``) so staff usually only type the URL. We run on a fresh registry
    cursor as superuser and commit once, rather than relying on session state.
    """

    def _read_json(self):
        try:
            raw = request.httprequest.get_data(as_text=True)
            return json.loads(raw) if raw else {}
        except (ValueError, TypeError):
            return {}

    def _dbname(self, data):
        return (
            (data.get("db") or "").strip()
            or (request.httprequest.headers.get("X-Odoo-Database") or "").strip()
            or (request.db or "")
        )

    def _run(self, data, method, **kwargs):
        db = self._dbname(data)
        if not db:
            return {
                "ok": False,
                "error": "This server hosts several databases. Enter yours under Advanced.",
            }
        try:
            registry = Registry(db)
        except Exception:
            return {"ok": False, "error": "Unknown database."}
        try:
            with registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                otp_model = env["cc.textile.whatsapp.login.otp"]
                result = getattr(otp_model, method)(**kwargs)
                cr.commit()
                if result.get("api_key"):
                    # The app stores this for its X-Odoo-Database header.
                    result["db"] = db
                return result
        except (UserError, AccessDenied) as err:
            # Expected, user-facing — surface the message but no internals.
            return {"ok": False, "error": str(err) or "Could not complete the request."}
        except Exception:
            _logger.exception("cc_textile_tablet_auth: %s failed", method)
            return {"ok": False, "error": "Something went wrong. Please try again."}

    @http.route(
        "/cc_textile/tablet/otp/send",
        type="http", auth="none", csrf=False, methods=["POST"], save_session=False,
    )
    def otp_send(self, **kw):
        data = self._read_json()
        phone = data.get("phone") or data.get("login") or ""
        result = self._run(data, "tablet_send_otp", phone=phone)
        return request.make_json_response(result)

    @http.route(
        "/cc_textile/tablet/otp/verify",
        type="http", auth="none", csrf=False, methods=["POST"], save_session=False,
    )
    def otp_verify(self, **kw):
        data = self._read_json()
        result = self._run(
            data,
            "tablet_verify_otp",
            token=data.get("token") or "",
            code=str(data.get("code") or ""),
        )
        return request.make_json_response(result)

    @http.route(
        "/cc_textile/tablet/password/login",
        type="http", auth="none", csrf=False, methods=["POST"], save_session=False,
    )
    def password_login(self, **kw):
        data = self._read_json()
        result = self._run(
            data,
            "tablet_password_login",
            login=data.get("login") or "",
            password=data.get("password") or "",
        )
        return request.make_json_response(result)
