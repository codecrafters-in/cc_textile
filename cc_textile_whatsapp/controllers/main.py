import json
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class CcWpWebhook(http.Controller):
    """Optional Interakt delivery/status webhook.

    Disabled unless an account has ``webhook_enabled`` set and the request
    carries the matching ``?token=``. Keeps WhatsApp costs/plumbing opt-in.
    """

    @http.route("/cc_whatsapp/webhook", type="http", auth="public", methods=["POST"],
                csrf=False, save_session=False)
    def interakt_webhook(self, **kwargs):
        token = kwargs.get("token")
        account = request.env["cc.wp.account"].sudo().search(
            [("webhook_enabled", "=", True), ("webhook_token", "=", token)], limit=1
        )
        if not token or not account:
            return request.make_json_response({"ok": False}, status=403)
        try:
            payload = json.loads(request.httprequest.get_data() or b"{}")
        except (ValueError, TypeError):
            return request.make_json_response({"ok": False}, status=400)
        # Interakt may wrap status objects under "data" or send them flat.
        data = payload.get("data") if isinstance(payload, dict) else None
        request.env["cc.wp.message"].sudo().record_webhook(data if isinstance(data, dict) else payload)
        return request.make_json_response({"ok": True})
