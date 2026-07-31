"""Thin wrapper around the Interakt public messaging API.

Mirrors the role of the enterprise ``whatsapp/tools/whatsapp_api.py`` but talks
to Interakt (https://www.interakt.shop/) instead of the Meta Cloud API.

The single public endpoint we use is::

    POST https://api.interakt.ai/v1/public/message/
    Authorization: Basic <api_key>
    Content-Type: application/json

Both *template* messages (proactive, require a pre-approved template) and
*free text* messages (only valid inside a 24h customer-service window) go
through the same endpoint with a different payload ``type``.
"""

import json
import logging
import urllib.error
import urllib.request

from odoo import _

_logger = logging.getLogger(__name__)

INTERAKT_ENDPOINT = "https://api.interakt.ai/v1/public/message/"
DEFAULT_TIMEOUT = 15


class InteraktError(Exception):
    """Raised when Interakt rejects a request.

    ``failure_type`` maps onto ``cc.wp.message.failure_type`` so the caller can
    record a meaningful state without re-parsing the error.
    """

    def __init__(self, message, failure_type="unknown", response=None):
        super().__init__(message)
        self.failure_type = failure_type
        self.response = response


class InteraktApi:
    def __init__(self, account):
        # ``account`` is a ``cc.wp.account`` recordset (single record).
        self.account = account
        # ``_()`` below resolves the language off ``self.env`` of the calling
        # frame. Without it Odoo cannot detect a language -- harmless for the
        # text, but it logs a WARNING with a full stack trace for every error
        # raised here, which in a cron thread buries the real failure.
        self.env = account.env
        self.api_key = account.sudo().api_key
        self.debug_logging = account.debug_logging

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------
    def send_template(self, country_code, phone_number, template_name, language="en",
                      body_values=None, header_values=None, button_values=None):
        """Send a pre-approved Interakt template message."""
        template = {
            "name": template_name,
            "languageCode": language or "en",
        }
        if body_values is not None:
            template["bodyValues"] = body_values
        if header_values is not None:
            template["headerValues"] = header_values
        if button_values is not None:
            template["buttonValues"] = button_values
        payload = {
            "countryCode": country_code,
            "phoneNumber": phone_number,
            "type": "Template",
            "template": template,
        }
        return self.send_raw(payload)

    def send_text(self, country_code, phone_number, body):
        """Send a free-text message (only delivered inside a 24h session)."""
        payload = {
            "countryCode": country_code,
            "phoneNumber": phone_number,
            "type": "Text",
            "data": {"message": body or ""},
        }
        return self.send_raw(payload)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def send_raw(self, payload):
        """POST a ready-built Interakt payload, returning the message uid."""
        if not self.api_key:
            raise InteraktError(_("Interakt API key is not configured."), "account")
        data = json.dumps(payload).encode()
        request = urllib.request.Request(
            INTERAKT_ENDPOINT,
            data=data,
            headers={
                "Authorization": f"Basic {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        self._log("Interakt request", payload)
        try:
            with urllib.request.urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
                body = response.read().decode()
        except urllib.error.HTTPError as error:
            body = error.read().decode() if error.fp else ""
            self._log("Interakt HTTP error %s" % error.code, body)
            detail = self._error_detail(body)
            message = (
                _("Interakt rejected the message (HTTP %(code)s): %(detail)s", code=error.code, detail=detail)
                if detail
                else _("Interakt rejected the message (HTTP %s).", error.code)
            )
            raise InteraktError(
                message,
                self._failure_type_from_status(error.code),
                body,
            )
        except urllib.error.URLError as error:
            self._log("Interakt connection error", str(error))
            raise InteraktError(_("Could not reach Interakt. Please try again."), "network")
        result = self._parse(body)
        self._log("Interakt response", result)
        # Interakt returns ``{"result": true, "id": "...", "message": "..."}``.
        if isinstance(result, dict) and result.get("result") is False:
            raise InteraktError(
                result.get("message") or _("Interakt could not send the message."),
                "whatsapp_recoverable",
                result,
            )
        return self._extract_uid(result)

    @staticmethod
    def _error_detail(body):
        """Pull a human-readable reason out of Interakt's error response body."""
        if not body:
            return ""
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            return body.strip()[:300]
        if isinstance(data, dict):
            for key in ("message", "error", "detail", "description"):
                if data.get(key):
                    return str(data[key])[:300]
            errors = data.get("errors")
            if errors:
                return json.dumps(errors)[:300]
        return json.dumps(data)[:300]

    @staticmethod
    def _parse(body):
        try:
            return json.loads(body or "{}")
        except json.JSONDecodeError:
            return {}

    @staticmethod
    def _extract_uid(result):
        if not isinstance(result, dict):
            return False
        return result.get("id") or result.get("messageId") or result.get("message_id") or False

    @staticmethod
    def _failure_type_from_status(status):
        if status in (401, 403):
            return "account"
        if status in (400, 422):
            return "template"
        if status == 429:
            return "whatsapp_recoverable"
        return "unknown"

    def _log(self, name, message):
        if not self.debug_logging:
            return
        try:
            self.account.sudo()._add_ir_log(name, message)
        except Exception:  # noqa: BLE001 - logging must never break a send
            _logger.debug("cc_textile_whatsapp: %s: %s", name, message)
