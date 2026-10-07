import re

from werkzeug.exceptions import Unauthorized

from odoo import models
from odoo.http import request


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _auth_method_fabtoryx_shop(cls):
        """Authenticate a Fabtoryx customer app call from its session token.

        Runs before the website pre-dispatch, so once the customer is on the
        environment the route behaves exactly like a logged-in /shop request
        (request.website, request.pricelist, request.cart, visibility rules).
        The werkzeug session stays stateless: the app never gets a cookie and
        a browser login is never touched (cc_textile_single_session).
        """
        header = request.httprequest.headers.get("Authorization") or ""
        match = re.match(r"^bearer\s+(.+)$", header, re.IGNORECASE)
        token = match.group(1).strip() if match else ""
        session = request.env["cc.textile.mobile.session"].sudo()._from_token(token)
        if not session:
            # Keep the revocation of an expired / blocked session: raising
            # rolls the request transaction back.
            request.env.cr.commit()
            raise Unauthorized("Session expired. Please sign in again.")
        request.update_env(user=session.user_id.id)
        request.session.can_save = False
        # Website code that asks "who is logged in?" reads the session, not the
        # environment (e.g. the B2B approval form). The session is never saved,
        # so this only lasts for this request.
        request.session.uid = session.user_id.id
        request.cc_mobile_session = session
