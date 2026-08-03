import json
import logging

from odoo import _, http
from odoo.addons.cc_textile_customer_approval.controllers.main import CCTextileAuthSignupHome
from odoo.addons.web.controllers.home import ensure_db
from odoo.addons.web.controllers.utils import _get_login_redirect_url
from odoo.http import request

_logger = logging.getLogger(__name__)

# The public login page only offers WhatsApp OTP and links to nothing else, so
# the classic email + password form lives on this unlisted URL. Staff reach it by
# typing the address; it is not discoverable from /web/login. To move the door
# elsewhere, change this path *and* the matching one in views/login_templates.xml.
PASSWORD_LOGIN_PATH = "/web/login/staff"


def _whatsapp_login_defaults():
    purpose = request.params.get("whatsapp_purpose")
    if purpose not in ("login", "signup"):
        purpose = "signup" if request.params.get("signup") == "1" else "login"
    return {
        "whatsapp_phone": request.params.get("whatsapp_phone"),
        "whatsapp_token": request.params.get("whatsapp_token"),
        "whatsapp_step": request.params.get("whatsapp_step") or "send",
        "whatsapp_purpose": purpose,
        "whatsapp_name": request.params.get("whatsapp_name"),
    }


class CCTextileWhatsAppLoginHome(CCTextileAuthSignupHome):
    @http.route()
    def web_login(self, redirect=None, **kw):
        response = super().web_login(redirect=redirect, **kw)
        if hasattr(response, "qcontext"):
            response.qcontext.update(_whatsapp_login_defaults())
        return response

    @http.route(
        PASSWORD_LOGIN_PATH,
        type="http",
        auth="public",
        methods=["GET", "POST"],
        website=True,
        sitemap=False,
        readonly=False,
    )
    def cc_textile_password_login(self, redirect=None, **kw):
        """Unlisted email + password login for staff.

        Serves the stock Odoo login flow, GET and POST alike, so a wrong password
        re-renders the password form here instead of bouncing back to the OTP
        page. The template decides which form to show from the request path.
        """
        return self.web_login(redirect=redirect, **kw)


class CCTextileWhatsAppLogin(http.Controller):
    def _render_login(self, values):
        ensure_db()
        base_values = {
            "databases": None,
            "disable_database_manager": True,
            "login": request.params.get("login"),
            "redirect": request.params.get("redirect"),
            "error": False,
            "message": False,
        }
        base_values.update(_whatsapp_login_defaults())
        base_values.update(values)
        response = request.render("web.login", base_values)
        response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
        return response

    @http.route("/web/whatsapp/login/send", type="http", auth="public", methods=["POST"], website=True, sitemap=False)
    def whatsapp_login_send(self, **post):
        ensure_db()
        phone = (post.get("whatsapp_phone") or "").strip()
        name = (post.get("whatsapp_name") or "").strip()
        purpose = "signup" if post.get("whatsapp_purpose") == "signup" else "login"
        redirect = post.get("redirect")
        try:
            otp = request.env["cc.textile.whatsapp.login.otp"].sudo().create_and_send(
                phone, purpose=purpose, name=name
            )
        except Exception as error:  # noqa: BLE001 - public route must not expose internals
            _logger.info("WhatsApp login OTP request failed: %s", error)
            return self._render_login({
                "error": str(error),
                "whatsapp_phone": phone,
                "whatsapp_name": name,
                "whatsapp_purpose": purpose,
                "redirect": redirect,
            })
        return self._render_login({
            "message": _("We sent a WhatsApp code to %s.", otp.masked_phone),
            "whatsapp_step": "verify",
            "whatsapp_phone": otp.phone_e164,
            "whatsapp_token": otp.get_public_token(),
            "whatsapp_purpose": purpose,
            "redirect": redirect,
        })

    @http.route("/web/whatsapp/login/verify", type="http", auth="public", methods=["POST"], website=True, sitemap=False)
    def whatsapp_login_verify(self, **post):
        ensure_db()
        token = (post.get("whatsapp_token") or "").strip()
        code = (post.get("whatsapp_code") or "").strip()
        redirect = post.get("redirect")
        Otp = request.env["cc.textile.whatsapp.login.otp"].sudo()
        try:
            otp, user = Otp.verify_for_login(token, code)
            credential = {
                "type": "cc_textile_whatsapp_otp",
                "login": user.login,
                "otp_id": otp.id,
                "otp_session_key": otp.session_key,
            }
            auth_info = request.session.authenticate(request.env, credential)
            request.params["login_success"] = True
            # Portal customers have no backend access. Approved customers go
            # straight to the shop home; everyone else lands on the account page
            # to complete/track their approval details.
            if redirect:
                target = redirect
            elif user.partner_id.cc_textile_is_approved_for_shop():
                target = "/"
            else:
                target = "/my/account"
            return request.redirect(_get_login_redirect_url(auth_info["uid"], redirect=target))
        except Exception as error:  # noqa: BLE001 - public route must not expose internals
            _logger.info("WhatsApp login OTP verify failed: %s", error)
            otp = Otp.search_by_public_token(token)
            return self._render_login({
                "error": str(error),
                "whatsapp_step": "verify" if otp else "send",
                "whatsapp_phone": otp.phone_e164 if otp else post.get("whatsapp_phone"),
                "whatsapp_token": token if otp else False,
                "whatsapp_purpose": otp.purpose if otp else post.get("whatsapp_purpose"),
                "redirect": redirect,
            })

    @http.route("/web/whatsapp/interakt/webhook", type="jsonrpc", auth="none", csrf=False, methods=["POST"])
    def interakt_webhook(self, **payload):
        request.env["cc.textile.whatsapp.login.otp"].sudo().record_interakt_webhook(payload)
        return {"ok": True}

    @http.route("/web/whatsapp/interakt/webhook", type="http", auth="none", csrf=False, methods=["POST"], sitemap=False)
    def interakt_webhook_http(self, **payload):
        body = request.httprequest.get_data(as_text=True)
        try:
            data = json.loads(body) if body else payload
        except json.JSONDecodeError:
            data = payload
        request.env["cc.textile.whatsapp.login.otp"].sudo().record_interakt_webhook(data)
        return request.make_json_response({"ok": True})
