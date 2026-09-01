from urllib.parse import urlencode

import werkzeug.exceptions

from odoo import models
from odoo.http import request

# Everything under these prefixes is customer-only. A visitor without shop
# access must land on the login page, never on a 404.
CC_TEXTILE_LOGIN_REQUIRED_PREFIXES = ("/shop",)


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _cc_textile_is_login_required_path(cls, path):
        return any(
            path == prefix or path.startswith(prefix + "/")
            for prefix in CC_TEXTILE_LOGIN_REQUIRED_PREFIXES
        )

    @classmethod
    def _cc_textile_shop_login_redirect(cls):
        """The login redirect to serve instead of this shop page, if any.

        ``None`` when the visitor may see the shop, so the request goes on as
        usual.
        """
        # Only plain page loads: a JSON/RPC call has no use for a redirect, and
        # a POST is never something we want to replay after login.
        if request.httprequest.method not in ("GET", "HEAD"):
            return None
        # ``request.website`` is only set later, by ``_frontend_pre_dispatch``.
        website = request.env["website"].get_current_website()
        if not website or website.has_ecommerce_access():
            return None
        target = request.httprequest.path
        # Taken raw so repeated filter params (``?attribute_values=1-6&
        # attribute_values=7-2``) survive the round trip through the login page.
        query = request.httprequest.query_string.decode()
        if query:
            target = f"{target}?{query}"
        return request.redirect("/web/login?" + urlencode({"redirect": target}))

    @classmethod
    def _pre_dispatch(cls, rule, args):
        """Send visitors without shop access to the login page.

        This has to happen before ``super()``: the record in a shop URL
        (``/shop/category/<slug>``, ``/shop/<product>``) is read and access
        checked while converting the route parameters, and the shop routes turn
        such an error into a 404 -- so the controller body, which is where core
        redirects to the login page, never runs for a logged-out visitor.

        ``rule.rule`` is the matched route pattern, already stripped of any
        language prefix, so ``/en/shop/...`` is covered as well.
        """
        routing = rule.endpoint.routing
        if (
            routing.get("type") == "http"
            and routing.get("website")
            and cls._cc_textile_is_login_required_path(rule.rule)
        ):
            redirect = cls._cc_textile_shop_login_redirect()
            if redirect is not None:
                werkzeug.exceptions.abort(redirect)
        super()._pre_dispatch(rule, args)

    @classmethod
    def _serve_fallback(cls):
        """The same gate for shop URLs that match no route at all.

        ``/shop/category`` without a slug, a stale link, a typo -- none of them
        reach ``_pre_dispatch``, so without this they would still answer a
        logged-out visitor with the 404 page.
        """
        if cls._cc_textile_is_login_required_path(request.httprequest.path):
            redirect = cls._cc_textile_shop_login_redirect()
            if redirect is not None:
                return redirect
        return super()._serve_fallback()
