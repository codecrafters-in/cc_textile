import json
import logging
import re
from urllib.parse import quote

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.phone_validation.tools import phone_validation

_logger = logging.getLogger(__name__)

PLACEHOLDER_RE = re.compile(r"{{\s*([\w.]+)\s*}}")

# Stand-in for a template value that resolved to nothing. WhatsApp refuses
# blank parameters outright, and Interakt drops them before counting, so one
# unconfigured value comes back as "Missing variable values for template's
# body, expected number of values are N" and the whole send fails.
BLANK_TEMPLATE_VALUE = "-"


class CcWpReports(models.Model):
    """WhatsApp template registry, modelled on ``ir.actions.report``.

    A report is bound to a model and carries either an Interakt approved
    template (proactive messages) or a free-text body (24h-session replies).
    Other modules call ``send()`` to deliver a message for one or more records.
    """

    _name = "cc.wp.reports"
    _description = "WhatsApp Report"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(
        copy=False,
        help="Stable technical code so other modules can fetch this report "
        "with ``cc.wp.reports._get_report(code)``.",
    )
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)

    model_id = fields.Many2one(
        "ir.model", string="Applies to", required=True, ondelete="cascade",
        help="Model whose records this report can be sent for.",
    )
    model = fields.Char(related="model_id.model", store=True, index=True, string="Model Name")

    report_type = fields.Selection(
        [("template", "Interakt Template"), ("free_text", "Free Text")],
        default="template",
        required=True,
    )
    interakt_template_name = fields.Char(
        string="Interakt Template Name",
        help="Name of the pre-approved template in the Interakt dashboard.",
    )
    lang_code = fields.Char(string="Language Code", default="en")

    header_type = fields.Selection(
        [("none", "None"), ("text", "Text"), ("image", "Image"), ("document", "Document")],
        default="none",
        required=True,
    )
    body = fields.Text(
        help="Message body. Use {{1}}, {{2}} for Interakt template variables or "
        "{{name}}, {{code}} for free-text placeholders. Also used as the chatter preview.",
    )
    footer_text = fields.Char()

    phone_field = fields.Char(
        string="Recipient Field",
        help="Dotted path to the recipient on the model, e.g. 'partner_id'. "
        "Leave empty when the record itself is a partner (or has a partner_id).",
    )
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

    variable_ids = fields.One2many("cc.wp.reports.variable", "report_id", string="Variables")
    group_ids = fields.Many2many("res.groups", string="Allowed Groups")
    domain = fields.Char(help="Optional domain restricting which records this report applies to.")

    _code_uniq = models.Constraint("unique(code)", "The report code must be unique.")

    # ------------------------------------------------------------------
    # Lookups
    # ------------------------------------------------------------------
    @api.model
    def _get_report(self, code):
        return self.search([("code", "=", code)], limit=1)

    @api.model
    def _can_use_whatsapp(self, model_name):
        """Whether the current user may send any WhatsApp report for ``model_name``."""
        if not model_name or not self.env.user._is_internal():
            return False
        reports = self.sudo().search([("model", "=", model_name)])
        user_groups = self.env.user.group_ids
        return any(not r.group_ids or (r.group_ids & user_groups) for r in reports)

    def _usable_for_model(self, model_name):
        """Subset of self the current user may use for ``model_name``."""
        user_groups = self.env.user.group_ids
        return self.filtered(
            lambda r: r.model == model_name and (not r.group_ids or (r.group_ids & user_groups))
        )

    # ------------------------------------------------------------------
    # Number helpers
    # ------------------------------------------------------------------
    @api.model
    def _default_dial_code(self):
        """Dialling code to assume when a number carries no country code.

        Comes from the WhatsApp account's *Default Country Code*, falling back
        to the company country and finally to India.
        """
        account = self.env["cc.wp.account"].sudo()._get_default_account()
        digits = "".join(ch for ch in (account.default_country_code or "") if ch.isdigit())
        if digits:
            return digits
        company_code = self.env.company.country_id.phone_code
        return str(company_code) if company_code else "91"

    @api.model
    def _dial_code_region(self, dial_code):
        """ISO code of the country owning ``dial_code``, as a parser hint."""
        try:
            phone_code = int(dial_code)
        except (TypeError, ValueError):
            return False
        country = self.env["res.country"].sudo().search(
            [("phone_code", "=", phone_code)], limit=1
        )
        return country.code or False

    @staticmethod
    def _is_e164(number):
        return bool(number) and number.startswith("+") and number[1:].isdigit()

    @api.model
    def _split_number(self, number):
        """Split a number into ('+CC', 'national') for Interakt.

        A number with no country code is read as local and gets the default
        dialling code: Interakt rejects a payload whose ``countryCode`` is
        empty (``{"countryCode": false, "phoneNumber": "8460300889"}``).
        """
        number = (number or "").strip()
        if not number:
            return (False, False)
        dial_code = self._default_dial_code()
        try:
            import phonenumbers

            parsed = phonenumbers.parse(number, self._dial_code_region(dial_code) or None)
            return ("+%d" % parsed.country_code, str(parsed.national_number))
        except Exception:  # noqa: BLE001
            digits = "".join(ch for ch in number if ch.isdigit())
            if not digits:
                return (False, False)
            if number.startswith("+") and len(digits) > 10:
                return ("+" + digits[:-10], digits[-10:])
            if digits.startswith(dial_code) and len(digits) > len(dial_code):
                return ("+" + dial_code, digits[len(dial_code):])
            return ("+" + dial_code, digits.lstrip("0") or digits)

    @api.model
    def _normalize_number(self, raw):
        """E.164 for ``raw`` using the account's default dialling code."""
        return self._to_e164(raw)

    @api.model
    def _to_e164(self, raw, dial_code=None, region=None):
        """Best-effort E.164 for a number a human typed, or ``False``.

        Customers leave the country code off ("8460300889"), and
        ``phone_format`` hands the input straight back when it cannot parse it
        -- that is what ``raise_exception=False`` does -- so the bare number
        used to travel all the way to Interakt and be rejected. Retry a
        local-looking number against ``dial_code`` (the account default when
        not given) before giving up, and never return anything but E.164.
        """
        raw = (raw or "").strip()
        if not raw:
            return False
        dial_code = "".join(ch for ch in (dial_code or "") if ch.isdigit()) or self._default_dial_code()
        region = region or self._dial_code_region(dial_code)
        digits = "".join(ch for ch in raw if ch.isdigit())
        # As typed (local region as the hint), then -- only when the digits
        # already open with the local dialling code -- as a number that lost
        # its "+", and finally as a purely local number. Without a "+" the
        # number is read as local: taking any digit string as international
        # would turn a mistyped "98765432320" into an Iranian (+98) number and
        # send the code to a stranger.
        candidates = [(raw, region)]
        if digits and not raw.startswith("+"):
            if digits.startswith(dial_code) and len(digits) > len(dial_code):
                candidates.append(("+" + digits, False))
            candidates.append(("+%s%s" % (dial_code, digits.lstrip("0") or digits), False))
        for candidate, hint in candidates:
            # ``raise_exception=True`` is the only way to tell a formatted
            # number from an unparseable one: with it False the helper returns
            # the candidate unchanged, which for "+9112345" already looks like
            # E.164. Odoo core guards ``_phone_format_number`` the same way.
            try:
                formatted = phone_validation.phone_format(
                    candidate, hint, False, force_format="E164", raise_exception=True
                )
            except UserError:
                continue
            if self._is_e164(formatted):
                return formatted
        # Nothing validated. Keep the digits with a country code anyway when the
        # length is at least plausible -- ``phonenumbers`` metadata lags newly
        # allocated mobile ranges, so "not valid" is not always "not real".
        if not digits:
            return False
        if raw.startswith("+") or (digits.startswith(dial_code) and len(digits) > len(dial_code)):
            fallback = "+" + digits
        else:
            fallback = "+%s%s" % (dial_code, digits.lstrip("0") or digits)
        return fallback if self._is_possible(fallback) else False

    @staticmethod
    def _is_possible(number):
        """Whether ``number`` is a possible *mobile* length for its country.

        Deliberately weaker than ``is_valid_number``, which checks the prefix
        against metadata that lags newly allocated ranges -- a real number can
        fail that. A number of the wrong length for a mobile ("98765432320",
        eleven digits) is a typo, and WhatsApp only reaches mobiles anyway.
        Passes everything when the library is missing.
        """
        try:
            import phonenumbers
            from phonenumbers import PhoneNumberType

            return phonenumbers.is_possible_number_for_type(
                phonenumbers.parse(number, None), PhoneNumberType.MOBILE
            )
        except Exception:  # noqa: BLE001 - no library / unparseable: do not block
            return True

    def _resolve_number(self, record):
        self.ensure_one()
        target = record
        if self.phone_field:
            value = record
            for part in self.phone_field.split("."):
                if not value:
                    return False
                value = getattr(value, part, False)
            target = value
        if hasattr(target, "_name"):
            if target._name == "res.partner":
                return target[:1]._whatsapp_phone()
            partner = getattr(target, "partner_id", False)
            if partner:
                return partner[:1]._whatsapp_phone()
            return False
        if isinstance(target, str):
            return self._normalize_number(target)
        return False

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _render_body(self, body, var_values):
        if not body:
            return ""
        return PLACEHOLDER_RE.sub(lambda m: str(var_values.get(m.group(1), m.group(0))), body)

    @api.model
    def _clean_template_value(self, value, fallback=False):
        """A single template value WhatsApp will accept.

        Meta rejects parameters that are empty or carry newlines and tabs, so a
        value that resolved to nothing falls back to the variable's default and
        finally to ``BLANK_TEMPLATE_VALUE`` -- a dash in the message beats a
        400 that loses it entirely.
        """
        for candidate in (value, fallback):
            if candidate is None or candidate is False:
                continue
            text = " ".join(str(candidate).split())
            if text:
                return text
        return BLANK_TEMPLATE_VALUE

    def _ordered_values(self, line_type, var_values):
        variables = self.variable_ids.filtered(lambda v: v.line_type == line_type).sorted(
            key=lambda v: v._sort_key()
        )
        return [
            self._clean_template_value(var_values.get(v.name), v.demo_value)
            for v in variables
        ]

    def _button_values(self, var_values):
        buttons = self.variable_ids.filtered(lambda v: v.line_type == "button").sorted(
            key=lambda v: v._sort_key()
        )
        return {
            str(i): [self._clean_template_value(var_values.get(v.name), v.demo_value)]
            for i, v in enumerate(buttons)
        }

    def _attachment_public_url(self, attachment):
        """Public URL WhatsApp/Interakt fetches the header document from.

        WhatsApp downloads link-based media on its own cloud servers, so the URL
        must be HTTPS, publicly reachable without a session, and **end with the
        file extension** (a query string after ``.pdf`` trips Meta's media
        validator → error 131053). We therefore serve it through our own
        ``/cc_whatsapp/media/<id>/<token>/<file>.pdf`` route (token in the path,
        no query string) rather than ``/web/content?...``.
        """
        attachment = attachment.sudo()
        token = attachment.access_token or attachment.generate_access_token()[0]
        icp = self.env["ir.config_parameter"].sudo()
        # WhatsApp fetches the document from this URL on its own servers, so it
        # must be a public HTTPS address — set web.base.url to your tunnel/domain.
        base_url = (icp.get_param("web.base.url") or "").rstrip("/")
        if any(host in base_url for host in ("localhost", "127.0.0.1", "0.0.0.0", "://192.168.", "://10.", "://172.")):
            _logger.warning(
                "cc_textile_whatsapp: web.base.url %r is not reachable from the "
                "internet — WhatsApp cannot fetch header documents (error 131053). "
                "Set web.base.url to a public HTTPS URL (your tunnel or domain).",
                base_url,
            )
        # The path must end with the extension; force ``.pdf`` when missing.
        name = attachment.name or "document.pdf"
        if not name.lower().endswith(".pdf") and (attachment.mimetype or "") == "application/pdf":
            name = "%s.pdf" % name
        return "%s/cc_whatsapp/media/%s/%s/%s" % (
            base_url, attachment.id, token, quote(name),
        )

    def _build_payload(self, number, var_values, attachment=None):
        """Build the Interakt payload + chatter preview from resolved values."""
        self.ensure_one()
        country_code, phone_number = self._split_number(number) if number else (False, False)
        preview = self._render_body(self.body, var_values)
        if self.report_type == "free_text":
            payload = {
                "countryCode": country_code,
                "phoneNumber": phone_number,
                "type": "Text",
                "data": {"message": preview},
            }
        else:
            template = {
                "name": self.interakt_template_name,
                "languageCode": self.lang_code or "en",
            }
            body_values = self._ordered_values("body", var_values)
            header_values = self._ordered_values("header", var_values)
            button_values = self._button_values(var_values)
            if body_values:
                template["bodyValues"] = body_values
            if header_values:
                template["headerValues"] = header_values
            if button_values:
                template["buttonValues"] = button_values
            # A document-header template carries one PDF: the header value is the
            # public URL Interakt fetches, plus the file name shown to the customer.
            if attachment is not None:
                template["headerValues"] = [self._attachment_public_url(attachment)]
                template["fileName"] = attachment.name or "document.pdf"
            payload = {
                "countryCode": country_code,
                "phoneNumber": phone_number,
                "type": "Template",
                "template": template,
            }
        return {"number": number, "payload": payload, "body": preview}

    def _render(self, record, values=None, attachment=None):
        """Render this report for ``record``; returns dict(number, payload, body)."""
        self.ensure_one()
        values = dict(values or {})
        number = self._resolve_number(record)
        var_values = self.variable_ids._get_values(record, values)
        return self._build_payload(number, var_values, attachment=attachment)

    # ------------------------------------------------------------------
    # Sending (public API for other modules)
    # ------------------------------------------------------------------
    def send(self, records, values=None, category=False, account=None, attachments=None, numbers=None):
        """Render and queue a WhatsApp message per record. Returns the messages.

        ``attachments`` attaches a PDF to a document-header template: pass a
        single ``ir.attachment`` (used for every record) or a dict keyed by
        record id. Interakt fetches the document by URL, so it must persist.

        ``numbers`` optionally overrides the recipient(s): pass a list of phone
        numbers to deliver the same (record-rendered) message to each of them
        (e.g. the customer *and* the agent). Blanks/duplicates are ignored.
        When omitted, the recipient is resolved from the record as before.
        """
        self.ensure_one()
        account = account or self.env["cc.wp.account"]._get_default_account()
        if not account:
            raise UserError(_("Configure a WhatsApp (Interakt) account first."))
        Message = self.env["cc.wp.message"]
        messages = Message
        for record in records:
            attachment = attachments.get(record.id) if isinstance(attachments, dict) else attachments
            var_values = self.variable_ids._get_values(record, dict(values or {}))
            if numbers:
                targets, seen = [], set()
                for raw in numbers:
                    normalized = self._normalize_number(raw)
                    if normalized and normalized not in seen:
                        seen.add(normalized)
                        targets.append(normalized)
            else:
                targets = [self._resolve_number(record)]
            common = {
                "report_id": self.id,
                "account_id": account.id,
                "model": record._name,
                "res_id": record.id,
                "category": category or self.category,
                "attachment_id": attachment.id if attachment else False,
            }
            if not any(targets):
                rendered = self._build_payload(False, var_values, attachment=attachment)
                messages |= Message.create({
                    **common,
                    "body": rendered["body"],
                    "mobile_number": False,
                    "state": "error",
                    "failure_type": "phone_invalid",
                    "failure_reason": _("No valid WhatsApp number found for this record."),
                })
                continue
            for number in targets:
                rendered = self._build_payload(number, var_values, attachment=attachment)
                if not rendered["number"]:
                    messages |= Message.create({
                        **common,
                        "body": rendered["body"],
                        "mobile_number": False,
                        "state": "error",
                        "failure_type": "phone_invalid",
                        "failure_reason": _("No valid WhatsApp number found."),
                    })
                    continue
                messages |= Message.create({
                    **common,
                    "body": rendered["body"],
                    "mobile_number": rendered["number"],
                    "payload_json": json.dumps(rendered["payload"]),
                    "payload_type": rendered["payload"]["type"],
                })
        messages.filtered(lambda m: m.state == "outgoing")._send()
        return messages

    def send_to_number(self, number, values=None, category=False, account=None):
        """Send a report to an explicit number with no source record.

        Used for flows like login OTP where the recipient has no document yet.
        Variables of type *Field* resolve to empty; pass values for the rest.
        Returns the single ``cc.wp.message``.
        """
        self.ensure_one()
        account = account or self.env["cc.wp.account"]._get_default_account()
        if not account:
            raise UserError(_("Configure a WhatsApp (Interakt) account first."))
        number = self._normalize_number(number)
        empty_record = self.env[self.model] if self.model in self.env else self.env["res.partner"]
        var_values = self.variable_ids._get_values(empty_record, dict(values or {}))
        rendered = self._build_payload(number, var_values)
        Message = self.env["cc.wp.message"]
        if not rendered["number"]:
            return Message.create({
                "report_id": self.id,
                "account_id": account.id,
                "body": rendered["body"],
                "category": category or self.category,
                "state": "error",
                "failure_type": "phone_invalid",
                "failure_reason": _("Invalid WhatsApp number."),
            })
        message = Message.create({
            "report_id": self.id,
            "account_id": account.id,
            "mobile_number": rendered["number"],
            "body": rendered["body"],
            "category": category or self.category,
            "payload_json": json.dumps(rendered["payload"]),
            "payload_type": rendered["payload"]["type"],
        })
        message._send()
        return message
