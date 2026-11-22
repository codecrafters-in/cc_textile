import json
import logging

from markupsafe import Markup

from odoo import _, api, fields, models

from ..tools.interakt_api import InteraktError

_logger = logging.getLogger(__name__)


class CcWpMessage(models.Model):
    _name = "cc.wp.message"
    _description = "WhatsApp Message"
    _order = "create_date desc, id desc"
    _rec_name = "mobile_number"

    mobile_number = fields.Char(string="Recipient")
    body = fields.Text()
    report_id = fields.Many2one("cc.wp.reports", string="Report", ondelete="set null")
    account_id = fields.Many2one("cc.wp.account", string="Account", ondelete="set null")

    message_type = fields.Selection(
        [("outbound", "Outbound"), ("inbound", "Inbound")],
        default="outbound",
        required=True,
    )
    state = fields.Selection(
        [
            ("outgoing", "Outgoing"),
            ("sent", "Sent"),
            ("delivered", "Delivered"),
            ("read", "Read"),
            ("error", "Error"),
            ("cancel", "Cancelled"),
        ],
        default="outgoing",
        required=True,
        index=True,
    )
    failure_type = fields.Selection(
        [
            ("account", "Account"),
            ("network", "Network"),
            ("phone_invalid", "Invalid Number"),
            ("template", "Template"),
            ("whatsapp_recoverable", "WhatsApp (recoverable)"),
            ("whatsapp_unrecoverable", "WhatsApp (unrecoverable)"),
            ("unknown", "Unknown"),
        ]
    )
    failure_reason = fields.Char()

    interakt_msg_uid = fields.Char(string="Interakt Message Id", copy=False, index=True)
    mail_message_id = fields.Many2one("mail.message", string="Chatter Message", ondelete="cascade")
    attachment_id = fields.Many2one("ir.attachment", string="Attachment", ondelete="set null")

    model = fields.Char(string="Document Model", index=True)
    res_id = fields.Many2oneReference(model_field="model", string="Document", index=True)
    category = fields.Selection(
        [
            ("otp", "OTP"),
            ("signup_pending", "Signup Pending"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("manual", "Manual"),
        ],
        default="manual",
    )

    payload_json = fields.Text(string="Interakt Payload", copy=False)
    payload_type = fields.Char()
    webhook_status = fields.Char(copy=False)
    webhook_payload = fields.Text(copy=False)

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def _send(self, with_commit=False):
        for message in self:
            if message.state != "outgoing":
                continue
            account = message.account_id or self.env["cc.wp.account"]._get_default_account()
            if not account:
                message._handle_error("account", _("No WhatsApp account is configured."))
                continue
            try:
                payload = json.loads(message.payload_json or "{}")
                uid = account._api().send_raw(payload)
            except InteraktError as error:
                message._handle_error(error.failure_type, str(error))
                message._post_in_chatter()
                continue
            except Exception as error:  # noqa: BLE001
                _logger.exception("cc_textile_whatsapp: unexpected send error")
                message._handle_error("unknown", str(error))
                message._post_in_chatter()
                continue
            message.write({
                "state": "sent",
                "interakt_msg_uid": uid or False,
                "failure_type": False,
                "failure_reason": False,
            })
            message._post_in_chatter()
            if with_commit:
                self.env.cr.commit()
        return True

    def _handle_error(self, failure_type, reason):
        self.write({
            "state": "error",
            "failure_type": failure_type or "unknown",
            "failure_reason": (reason or "")[:500],
        })

    def _chatter_body(self):
        self.ensure_one()
        status_label = dict(self._fields["state"].selection).get(self.state, self.state)
        header = _("WhatsApp message to %s — %s", self.mobile_number or "?", status_label)
        body_html = (self.body or "").replace("\n", "<br/>")
        snippet = Markup("<p><b>%s</b></p><blockquote>%s</blockquote>") % (header, Markup(body_html))
        if self.state == "error" and self.failure_reason:
            snippet += Markup("<p class='text-danger'>%s</p>") % self.failure_reason
        return snippet

    def _post_in_chatter(self):
        # OTP codes must never be written into a record's chatter.
        for message in self.filtered(lambda m: m.model and m.res_id and m.category != "otp"):
            record = self.env[message.model].browse(message.res_id).exists()
            if not record or not hasattr(record, "message_post"):
                continue
            mail_message = record.message_post(
                body=message._chatter_body(),
                message_type="whatsapp_message",
                subtype_xmlid="mail.mt_note",
                author_id=self.env.user.partner_id.id,
            )
            message.mail_message_id = mail_message.id

    # ------------------------------------------------------------------
    # Webhook
    # ------------------------------------------------------------------
    @api.model
    def record_webhook(self, payload):
        """Apply an Interakt status webhook to the matching message.

        Interakt sends ``{"type": "message_api_failed", "data": {"customer":
        {...}, "message": {"id", "message_status", "channel_failure_reason",
        "channel_error_code", ...}}}``. Older/flat shapes (``{"id", "status"}``)
        are still accepted. A late "sent"/"delivered" never downgrades a
        message that is already further along (e.g. read).
        """
        if not isinstance(payload, dict):
            return False
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        msg = data.get("message") if isinstance(data.get("message"), dict) else data
        uid = msg.get("id") or msg.get("messageId") or msg.get("message_id")
        if not uid:
            return False
        message = self.search([("interakt_msg_uid", "=", uid)], limit=1)
        if not message:
            return False
        status = (
            msg.get("message_status") or msg.get("status")
            or payload.get("type") or msg.get("event") or msg.get("type") or ""
        ).lower()
        if status.startswith("message_api_"):
            status = status[len("message_api_"):]
        vals = {
            "webhook_status": status,
            "webhook_payload": json.dumps(payload, sort_keys=True),
        }
        if status == "failed":
            code = msg.get("channel_error_code")
            reason = msg.get("channel_failure_reason") or _("WhatsApp did not deliver the message.")
            vals.update({
                "state": "error",
                "failure_type": "whatsapp_unrecoverable",
                "failure_reason": ("%s - %s" % (code, reason) if code else reason)[:500],
            })
        else:
            rank = {"outgoing": 0, "sent": 1, "delivered": 2, "read": 3}
            if status in rank and message.state in rank and rank[status] > rank[message.state]:
                vals["state"] = status
        message.write(vals)
        return True
