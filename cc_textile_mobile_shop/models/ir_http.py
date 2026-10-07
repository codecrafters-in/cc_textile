import re

import werkzeug.exceptions
from werkzeug.exceptions import Unauthorized

from odoo import models
from odoo.http import Response, request

API_PREFIX = "/fabtoryx/shop/v1/"
CORS_HEADERS = "Origin, Content-Type, Accept, Authorization, X-Odoo-Database"


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    # ── browser access (development only) ─────────────────────────────────────
    @classmethod
    def _fabtoryx_cors_origin(cls):
        """The calling origin when it may use the customer API from a browser.

        The phone app needs no CORS. A browser build can't block screenshots
        and its location is easy to fake, so browser access is off unless the
        origin is listed in ``cc_textile_mobile_shop.cors_origins``
        (comma-separated, e.g. ``http://localhost:8081``) -- meant for
        trying the app in the Expo web preview, not for customers.
        """
        httprequest = request.httprequest
        origin = (httprequest.headers.get("Origin") or "").rstrip("/")
        if not origin or not httprequest.path.startswith(API_PREFIX) or not request.db:
            return None
        raw = request.env["ir.config_parameter"].sudo().get_param("cc_textile_mobile_shop.cors_origins") or ""
        allowed = {item.strip().rstrip("/") for item in raw.split(",") if item.strip()}
        return origin if origin in allowed else None

    @classmethod
    def _fabtoryx_cors_headers(cls, origin):
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": CORS_HEADERS,
            "Access-Control-Max-Age": "86400",
            "Vary": "Origin",
        }

    @classmethod
    def _pre_dispatch(cls, rule, args):
        if request.httprequest.method == "OPTIONS" and request.httprequest.path.startswith(API_PREFIX):
            origin = cls._fabtoryx_cors_origin()
            response = Response(status=204)
            if origin:
                response.headers.update(cls._fabtoryx_cors_headers(origin))
            werkzeug.exceptions.abort(response)
        return super()._pre_dispatch(rule, args)

    @classmethod
    def _post_dispatch(cls, response):
        super()._post_dispatch(response)
        origin = cls._fabtoryx_cors_origin()
        if origin and response is not None and hasattr(response, "headers"):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Vary"] = "Origin"

    # ── customer session token ────────────────────────────────────────────────
    @classmethod
    def _auth_method_fabtoryx_shop(cls):
        """Authenticate a Fabtoryx customer app call from its session token.

        Runs before the website pre-dispatch, so once the customer is on the
        environment the route behaves exactly like a logged-in /shop request
        (request.website, request.pricelist, request.cart, visibility rules).
        The werkzeug session stays stateless: the app never gets a cookie and
        a browser login is never touched (cc_textile_single_session).
        """
        if request.httprequest.method == "OPTIONS":
            return  # browser preflight carries no token; answered in _pre_dispatch
        header = request.httprequest.headers.get("Authorization") or ""
        match = re.match(r"^bearer\s+(.+)$", header, re.IGNORECASE)
        token = match.group(1).strip() if match else ""
        session = request.env["cc.textile.mobile.session"].sudo()._from_token(token)
        if not session:
            # Keep the revocation of an expired / blocked session: raising
            # rolls the request transaction back.
            request.env.cr.commit()
            origin = cls._fabtoryx_cors_origin()
            # the app only reads the status; the CORS headers let a browser see it
            response = Unauthorized().get_response()
            if origin:
                response.headers.update(cls._fabtoryx_cors_headers(origin))
            raise Unauthorized(response=response)
        request.update_env(user=session.user_id.id)
        request.session.can_save = False
        # Website code that asks "who is logged in?" reads the session, not the
        # environment (e.g. the B2B approval form). The session is never saved,
        # so this only lasts for this request.
        request.session.uid = session.user_id.id
        request.cc_mobile_session = session
