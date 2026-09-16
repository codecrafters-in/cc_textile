from odoo import http
from odoo.http import request

from odoo.addons.auth_totp.controllers.home import Home as TotpHome
from odoo.addons.cc_textile_single_session.models.res_users import PENDING_SESSION_KEY


class Home(TotpHome):
    @http.route()
    def web_totp(self, redirect=None, **kwargs):
        response = super().web_totp(redirect=redirect, **kwargs)
        session = request.session
        if session.uid and session.get(PENDING_SESSION_KEY) == session.uid:
            del session[PENDING_SESSION_KEY]
            user = request.env["res.users"].browse(session.uid)
            user._cc_single_session_start()
            # finalize() already computed the token with the old key.
            session.session_token = user._compute_session_token(session.sid)
        return response


class CCTextileSingleSession(http.Controller):
    @http.route(
        "/cc_textile/single_session/check",
        type="jsonrpc",
        auth="public",
        readonly=True,
        sitemap=False,
    )
    def check(self):
        """Tell an open page whether its session is still logged in.

        Authentication runs before this method: a session ended by a login
        elsewhere has already been logged out, so ``uid`` is empty here.
        """
        return bool(request.session.uid)
