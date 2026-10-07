import json
import logging

from odoo import SUPERUSER_ID, api, http
from odoo.exceptions import AccessDenied, UserError
from odoo.http import request

from ..models.whatsapp_login_otp import MobileShopGeoError

try:  # Odoo <= 18
    from odoo.modules.registry import Registry
except ImportError:  # Odoo 19+
    from odoo.orm.registry import Registry

_logger = logging.getLogger(__name__)


class FabtoryxShopAuth(http.Controller):
    """Public, stateless sign-in endpoints for the customer app.

    Same shape as cc_textile_tablet_auth: the customer typed the shop URL (and
    maybe a database), so the routes are ``auth="none"`` and open the database
    named in the ``X-Odoo-Database`` header or the body. A refused location is
    logged on a fresh transaction after the login one is rolled back.
    """

    def _read_json(self):
        try:
            raw = request.httprequest.get_data(as_text=True)
            data = json.loads(raw) if raw else {}
            return data if isinstance(data, dict) else {}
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
            return {"ok": False, "error": "Database is required."}
        try:
            registry = Registry(db)
        except Exception:
            return {"ok": False, "error": "Unknown database."}
        geo_error = None
        try:
            with registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                if "cc.textile.mobile.session" not in env:
                    return {"ok": False, "error": "The Fabtoryx shop module is not installed on this server."}
                try:
                    result = getattr(env["cc.textile.whatsapp.login.otp"], method)(**kwargs)
                    cr.commit()
                    return result
                except MobileShopGeoError as err:
                    cr.rollback()
                    geo_error = err
                    env["cc.textile.mobile.event"]._log(
                        "login_blocked",
                        partner=env["res.partner"].browse(err.partner_id),
                        geo_result=err.evaluation,
                        phone=err.phone,
                        note=err.code,
                    )
                    cr.commit()
        except (UserError, AccessDenied) as err:
            return {"ok": False, "error": str(err) or "Could not complete the request."}
        except Exception:
            _logger.exception("cc_textile_mobile_shop: %s failed", method)
            return {"ok": False, "error": "Something went wrong. Please try again."}
        return {"ok": False, "code": geo_error.code, "error": str(geo_error)}

    @http.route("/fabtoryx/shop/v1/ping", type="http", auth="none", csrf=False, methods=["GET", "POST", "OPTIONS"], save_session=False)
    def ping(self, **kw):
        """Lets the login screen check the URL/database before asking for a phone."""
        data = self._read_json()
        db = self._dbname(data) or kw.get("db") or ""
        ok = False
        if db:
            try:
                with Registry(db).cursor() as cr:
                    ok = "cc.textile.mobile.session" in api.Environment(cr, SUPERUSER_ID, {})
            except Exception:
                ok = False
        return request.make_json_response({"ok": ok, "db": db, "api": 1})

    @http.route("/fabtoryx/shop/v1/auth/otp/send", type="http", auth="none", csrf=False, methods=["POST", "OPTIONS"], save_session=False, readonly=False)
    def otp_send(self, **kw):
        data = self._read_json()
        result = self._run(
            data,
            "mobile_send_otp",
            phone=data.get("phone") or "",
            purpose="signup" if data.get("purpose") == "signup" else "login",
            name=data.get("name") or None,
            geo=data.get("geo"),
        )
        return request.make_json_response(result)

    @http.route("/fabtoryx/shop/v1/auth/otp/verify", type="http", auth="none", csrf=False, methods=["POST", "OPTIONS"], save_session=False, readonly=False)
    def otp_verify(self, **kw):
        data = self._read_json()
        result = self._run(
            data,
            "mobile_verify_otp",
            token=data.get("token") or "",
            code=str(data.get("code") or ""),
            device=data.get("device"),
            geo=data.get("geo"),
            ip=request.httprequest.remote_addr,
        )
        return request.make_json_response(result)
