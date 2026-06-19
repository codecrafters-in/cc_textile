import hashlib
import hmac
import json
import logging
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, UserError

from odoo.addons.phone_validation.tools import phone_validation

_logger = logging.getLogger(__name__)


class CCTextileWhatsAppLoginOtp(models.Model):
    _name = "cc.textile.whatsapp.login.otp"
    _description = "CC Textile WhatsApp Login OTP"
    _order = "create_date desc"

    phone_e164 = fields.Char(required=True, index=True, readonly=True)
    masked_phone = fields.Char(compute="_compute_masked_phone")
    code_hash = fields.Char(required=True, readonly=True)
    public_token_hash = fields.Char(required=True, index=True, readonly=True)
    session_key = fields.Char(readonly=True)
    expires_at = fields.Datetime(required=True, readonly=True)
    last_sent_at = fields.Datetime(readonly=True)
    attempts = fields.Integer(default=0, readonly=True)
    max_attempts = fields.Integer(default=5, readonly=True)
    interakt_message_id = fields.Char(readonly=True)
    webhook_status = fields.Char(readonly=True)
    webhook_payload = fields.Text(readonly=True)
    user_id = fields.Many2one("res.users", readonly=True)
    state = fields.Selection(
        [
            ("sent", "Sent"),
            ("verified", "Verified"),
            ("expired", "Expired"),
            ("failed", "Failed"),
        ],
        default="sent",
        required=True,
        index=True,
        readonly=True,
    )
    ip_address = fields.Char(readonly=True)
    purpose = fields.Selection(
        [("login", "Login"), ("signup", "Signup")],
        default="login",
        required=True,
        readonly=True,
    )
    signup_name = fields.Char(readonly=True)

    @api.depends("phone_e164")
    def _compute_masked_phone(self):
        for otp in self:
            phone = otp.phone_e164 or ""
            otp.masked_phone = f"{phone[:3]}*****{phone[-3:]}" if len(phone) > 7 else phone

    @api.model
    def _param(self, key, default=False):
        return self.env["ir.config_parameter"].sudo().get_param(f"cc_textile_whatsapp_login.{key}", default)

    @api.model
    def _bool_param(self, key):
        # Settings store booleans as the strings "True"/"False", so a plain
        # truthiness check on the raw value is wrong ("False" is truthy).
        return str(self._param(key)).strip().lower() in ("1", "true", "yes", "on", "t")

    @api.model
    def _internal_login_allowed(self):
        """Whether internal/staff users may use website WhatsApp OTP login.

        Off by default: WhatsApp OTP is a weak factor for a privileged backend
        account (SIM-swap / borrowed phone). Turn on with the config parameter
        ``cc_textile_whatsapp_login.allow_internal`` only if you accept that risk.
        """
        return self._bool_param("allow_internal")

    @api.model
    def _int_param(self, key, default):
        try:
            return max(int(self._param(key, default)), 1)
        except (TypeError, ValueError):
            return default

    @api.model
    def _secret(self):
        return self.env["ir.config_parameter"].sudo().get_param("database.secret") or self.env["ir.config_parameter"].sudo().get_param("database.uuid") or "cc-textile"

    @api.model
    def _hash_value(self, value):
        return hmac.new(self._secret().encode(), (value or "").encode(), hashlib.sha256).hexdigest()

    @api.model
    def normalize_phone(self, phone, country=False):
        phone = (phone or "").strip()
        if not phone:
            return False
        country_code = country.code if country else False
        country_phone_code = country.phone_code if country else False
        if not country_code:
            default_country_code = (self._param("default_country_code", "+91") or "+91").lstrip("+")
            country = self.env["res.country"].sudo().search([("phone_code", "=", default_country_code)], limit=1)
            country_code = country.code or "IN"
            country_phone_code = country.phone_code or default_country_code
        formatted = phone_validation.phone_format(
            phone,
            country_code,
            country_phone_code,
            force_format="E164",
            raise_exception=False,
        )
        if formatted:
            return formatted
        digits = "".join(ch for ch in phone if ch.isdigit())
        if not digits:
            return False
        if phone.startswith("+"):
            return f"+{digits}"
        return f"+{country_phone_code}{digits.lstrip('0')}"

    @api.model
    def _request_ip(self):
        try:
            from odoo.http import request as http_request

            return http_request.httprequest.environ.get("REMOTE_ADDR")
        except RuntimeError:
            return False

    @api.model
    def _check_resend_cooldown(self, phone_e164):
        cooldown = self._int_param("resend_cooldown_seconds", 60)
        latest = self.search([("phone_e164", "=", phone_e164)], limit=1)
        if latest and latest.last_sent_at:
            elapsed = fields.Datetime.now() - latest.last_sent_at
            if elapsed.total_seconds() < cooldown:
                raise UserError(_("Please wait before requesting another WhatsApp code."))

    @api.model
    def _find_login_partners(self, phone_e164):
        """Partners whose WhatsApp number matches, as the login resolver sees them."""
        return self.env["res.partner"].sudo().search([("phone_sanitized", "=", phone_e164)])

    def _cc_textile_login_blocked(self, phone_e164):
        """True if a customer on this number has a blocked B2B account, so we
        must not even send an OTP."""
        for partner in self._find_login_partners(phone_e164):
            if "blocked" in (
                partner.cc_textile_approval_state,
                partner.commercial_partner_id.cc_textile_approval_state,
            ):
                return True
        return False

    @api.model
    def _classify_number(self, phone_e164):
        """Decide what a number means *before* spending an OTP send.

        Returns one of:
        - ``"internal"``  number belongs to a staff account (WhatsApp OTP not allowed),
        - ``"existing"``  a customer contact/user exists (login allowed),
        - ``"none"``      no contact at all (must sign up).
        """
        partners = self._find_login_partners(phone_e164)
        if not partners:
            return "none"
        active_users = partners.user_ids.filtered(lambda user: user.active)
        if not self._internal_login_allowed() and active_users.filtered(lambda user: user._is_internal()):
            return "internal"
        return "existing"

    @api.model
    def create_and_send(self, phone, purpose="login", name=None):
        if not self._bool_param("enabled"):
            raise UserError(_("WhatsApp login is not enabled."))
        phone_e164 = self.normalize_phone(phone)
        if not phone_e164:
            raise UserError(_("Enter a valid WhatsApp number."))
        purpose = "signup" if purpose == "signup" else "login"
        name = (name or "").strip()
        # Decide what the number means *before* spending an OTP send.
        status = self._classify_number(phone_e164)
        if status == "internal":
            raise UserError(_("This WhatsApp number belongs to a staff account. Please use email/password login."))
        if purpose == "login" and self._cc_textile_login_blocked(phone_e164):
            raise UserError(_(
                "Your account has been flagged by the system. Please contact us directly to continue."
            ))
        if purpose == "signup":
            if status != "none":
                raise UserError(_("An account already exists for this WhatsApp number. Please log in instead."))
            if not name:
                raise UserError(_("Please enter your name to sign up."))
        elif status == "none":
            raise UserError(_("No account is linked to this WhatsApp number. Please sign up first."))
        self._check_resend_cooldown(phone_e164)
        code = f"{secrets.randbelow(1000000):06d}"
        public_token = secrets.token_urlsafe(24)
        session_key = secrets.token_urlsafe(24)
        now = fields.Datetime.now()
        otp = self.create({
            "phone_e164": phone_e164,
            "code_hash": self._hash_value(f"{phone_e164}:{code}"),
            "public_token_hash": self._hash_value(public_token),
            "session_key": session_key,
            "expires_at": now + timedelta(minutes=self._int_param("otp_validity_minutes", 5)),
            "last_sent_at": now,
            "max_attempts": self._int_param("max_attempts", 5),
            "ip_address": self._request_ip(),
            "purpose": purpose,
            "signup_name": name or False,
        }).with_context(cc_textile_whatsapp_public_token=public_token)
        try:
            message_id = otp._send_interakt_message(code)
        except Exception:
            otp.write({"state": "failed"})
            raise
        if message_id:
            otp.write({"interakt_message_id": message_id})
        return otp

    def get_public_token(self):
        self.ensure_one()
        return self.env.context.get("cc_textile_whatsapp_public_token")

    def _send_interakt_message(self, code):
        """Send the OTP through the shared WhatsApp engine (cc.wp.reports)."""
        self.ensure_one()
        report = self.env["cc.wp.reports"]._get_report("otp")
        if not report:
            raise UserError(_("The Login OTP WhatsApp report is not configured."))
        minutes = self._int_param("otp_validity_minutes", 5)
        message = report.send_to_number(
            self.phone_e164,
            values={"code": code, "minutes": minutes},
            category="otp",
        )
        if message.state == "error":
            _logger.info("Interakt OTP send failed: %s", message.failure_reason)
            raise UserError(message.failure_reason or _("Could not send WhatsApp code. Please try again."))
        return message.interakt_msg_uid

    @api.model
    def search_by_public_token(self, token):
        if not token:
            return self.browse()
        return self.search([("public_token_hash", "=", self._hash_value(token))], limit=1)

    def _expire_if_needed(self):
        for otp in self.filtered(lambda rec: rec.state == "sent" and rec.expires_at < fields.Datetime.now()):
            otp.write({"state": "expired"})

    @api.model
    def verify_for_login(self, token, code):
        otp = self.search_by_public_token(token)
        if not otp:
            raise AccessDenied(_("Invalid WhatsApp code."))
        otp._expire_if_needed()
        if otp.state != "sent":
            raise AccessDenied(_("This WhatsApp code is no longer valid."))
        if otp.attempts >= otp.max_attempts:
            otp.write({"state": "failed"})
            raise AccessDenied(_("Too many incorrect attempts. Request a new code."))
        otp.write({"attempts": otp.attempts + 1})
        if not hmac.compare_digest(otp.code_hash, self._hash_value(f"{otp.phone_e164}:{code}")):
            raise AccessDenied(_("Invalid WhatsApp code."))
        user = otp._resolve_login_user()
        otp.write({"state": "verified", "user_id": user.id})
        return otp, user

    def _resolve_login_user(self):
        self.ensure_one()
        Partner = self.env["res.partner"].sudo()
        # ``phone_sanitized`` (phone_validation) holds the E.164 number and is the
        # single source of truth for the WhatsApp login number.
        partners = Partner.search([("phone_sanitized", "=", self.phone_e164)])
        users = partners.user_ids.filtered(lambda user: user.active)
        if not self._internal_login_allowed():
            if users.filtered(lambda user: user._is_internal()):
                raise AccessDenied(_("This WhatsApp number is linked to an internal account. Use password login."))
            users = users.filtered(lambda user: not user._is_internal())
        if len(users) > 1:
            raise AccessDenied(_("Multiple accounts use this WhatsApp number. Please contact support."))
        if users:
            return users[0]
        if len(partners) > 1:
            raise AccessDenied(_("Multiple customers use this WhatsApp number. Please contact support."))
        if self.purpose == "signup":
            # Brand-new customer: create the contact (with the name they gave) and user.
            partner = partners[:1] or Partner.create({
                "name": (self.signup_name or "").strip() or self.phone_e164,
                "phone": self.phone_e164,
            })
            return self._create_portal_user(partner)
        # Login: an existing contact may not have a portal user yet (e.g. created in
        # the backend). Create the user for them, but never a brand-new contact.
        if partners:
            return self._create_portal_user(partners[:1])
        raise AccessDenied(_("No account is linked to this WhatsApp number. Please sign up first."))

    def _create_portal_user(self, partner):
        login = f"whatsapp:{self.phone_e164}"
        existing = self.env["res.users"].sudo().search([("login", "=", login)], limit=1)
        if existing:
            return existing
        values = {
            "login": login,
            "name": partner.name or self.phone_e164,
            "partner_id": partner.id,
            "email": partner.email or False,
            "password": secrets.token_urlsafe(32),
        }
        return self.env["res.users"].sudo()._signup_create_user(values)

    @api.model
    def record_interakt_webhook(self, payload):
        message_id = payload.get("messageId") or payload.get("message_id") or payload.get("id")
        if not message_id:
            return False
        otp = self.search([("interakt_message_id", "=", message_id)], limit=1)
        if not otp:
            return False
        status = payload.get("status") or payload.get("event") or payload.get("type")
        otp.write({
            "webhook_status": status,
            "webhook_payload": json.dumps(payload, sort_keys=True),
        })
        return True
