import json
import logging

from odoo import http
from odoo.http import request
from odoo.tools import consteq

_logger = logging.getLogger(__name__)


class CcWpMedia(http.Controller):
    """Public, token-protected media URL for WhatsApp header documents.

    WhatsApp/Interakt downloads header media by URL on its own cloud servers, so
    the link must be public and end with the file extension (a query string
    after ``.pdf`` trips Meta → error 131053). This route serves the attachment
    at ``/cc_whatsapp/media/<id>/<token>/<file>.pdf`` — token in the path, no
    query string — using the attachment's own access token for authorization.
    """

    @http.route(
        "/cc_whatsapp/media/<int:attachment_id>/<string:token>/<string:filename>",
        type="http", auth="public", methods=["GET"], csrf=False,
    )
    def cc_whatsapp_media(self, attachment_id, token, filename, **kwargs):
        attachment = request.env["ir.attachment"].sudo().browse(attachment_id).exists()
        if not attachment or not attachment.access_token or not consteq(attachment.access_token, token):
            return request.not_found()
        # Stream with the attachment's own mimetype (e.g. application/pdf),
        # inline and without a redirect — the same primitive /web/content uses.
        stream = request.env["ir.binary"]._get_stream_from(attachment)
        return stream.get_response(as_attachment=False)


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
        raw = request.httprequest.get_data() or b"{}"
        if not account._check_webhook_signature(
            raw, request.httprequest.headers.get("Interakt-Signature")
        ):
            return request.make_json_response({"ok": False}, status=403)
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            return request.make_json_response({"ok": False}, status=400)
        request.env["cc.wp.message"].sudo().record_webhook(payload)
        return request.make_json_response({"ok": True})
