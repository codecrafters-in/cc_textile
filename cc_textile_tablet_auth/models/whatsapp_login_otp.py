import hmac
import logging
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessDenied, UserError

_logger = logging.getLogger(__name__)

# Personal API keys minted for the tablet carry this description so they can be
# spotted (and revoked) in Settings > Users > API Keys.
API_KEY_NAME = "Fabtoryx Tablet"


class CCTextileWhatsAppLoginOtp(models.Model):
    """Tablet (staff) OTP login on top of the customer WhatsApp-login OTP model.

    The base model (``cc_textile_whatsapp_login``) is built for *portal
    customers* and explicitly refuses internal/staff accounts. The tablet app is
    the opposite: it signs in *internal* users and needs an Odoo **API key** for
    the /json/2 Bearer transport (not a portal session cookie). We reuse the OTP
    primitives (phone normalisation, code/token hashing, the Interakt send
    engine, cooldown) and add staff-aware send/verify that mints an API key.
    """

    _inherit = "cc.textile.whatsapp.login.otp"

    # ── config helpers (separate ``cc_textile_tablet_auth.*`` namespace) ──────
    @api.model
    def _tablet_param(self, key, default=False):
        return self.env["ir.config_parameter"].sudo().get_param(
            "cc_textile_tablet_auth.%s" % key, default
        )

    @api.model
    def _tablet_enabled(self):
        return str(self._tablet_param("enabled", "True")).strip().lower() in (
            "1", "true", "yes", "on", "t",
        )

    @api.model
    def _tablet_dev_code(self):
        """A fixed dev code that skips the WhatsApp send, or False in production.

        Set ``cc_textile_tablet_auth.dev_fixed_code`` to a 4–8 digit number to
        test the flow without Interakt. A real staff phone is still required, so
        it is not a blanket backdoor — but never leave it set in production.
        """
        code = str(self._tablet_param("dev_fixed_code", "") or "").strip()
        return code if code.isdigit() and 4 <= len(code) <= 8 else False

    # ── user resolution ──────────────────────────────────────────────────────
    @api.model
    def _tablet_resolve_internal_user(self, phone_e164):
        """The single active *internal* user whose contact carries this number."""
        partners = self.env["res.partner"].sudo().search(
            [("phone_sanitized", "=", phone_e164)]
        )
        users = partners.user_ids.filtered(
            lambda u: u.active and u._is_internal()
        )
        if not users:
            raise UserError(_(
                "No staff account is linked to this mobile number. Ask an "
                "administrator to set your mobile on your user, or sign in with "
                "an API key."
            ))
        if len(users) > 1:
            raise UserError(_(
                "More than one staff account uses this mobile number. Please "
                "sign in with an API key."
            ))
        return users[0]

    # ── public flow: send ─────────────────────────────────────────────────────
    @api.model
    def tablet_send_otp(self, phone):
        """Resolve the staff user, send (or stage) an OTP, return a public token."""
        if not self._tablet_enabled():
            raise UserError(_("Tablet OTP login is disabled."))
        phone_e164 = self.normalize_phone(phone)
        if not phone_e164:
            raise UserError(_("Enter a valid mobile number."))
        user = self._tablet_resolve_internal_user(phone_e164)
        self._check_resend_cooldown(phone_e164)

        dev_code = self._tablet_dev_code()
        code = dev_code or f"{secrets.randbelow(1000000):06d}"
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
            "purpose": "login",
            "user_id": user.id,
        }).with_context(cc_textile_whatsapp_public_token=public_token)

        if not dev_code:
            try:
                message_id = otp._send_interakt_message(code)
            except Exception:
                otp.write({"state": "failed"})
                raise
            if message_id:
                otp.write({"interakt_message_id": message_id})
        else:
            _logger.warning(
                "cc_textile_tablet_auth: dev_fixed_code is set — OTP send skipped "
                "for %s. Do not use in production.", otp.masked_phone,
            )

        return {"ok": True, "token": public_token, "masked": otp.masked_phone}

    # ── public flow: verify + mint key ────────────────────────────────────────
    @api.model
    def tablet_verify_otp(self, token, code):
        """Verify the OTP and mint a personal Odoo API key for the staff user."""
        otp = self.search_by_public_token(token)
        if not otp:
            raise AccessDenied(_("Invalid code."))
        otp._expire_if_needed()
        if otp.state != "sent":
            raise AccessDenied(_("This code is no longer valid. Request a new one."))
        if otp.attempts >= otp.max_attempts:
            otp.write({"state": "failed"})
            raise AccessDenied(_("Too many incorrect attempts. Request a new code."))
        otp.write({"attempts": otp.attempts + 1})
        if not hmac.compare_digest(otp.code_hash, self._hash_value(f"{otp.phone_e164}:{(code or '').strip()}")):
            raise AccessDenied(_("Invalid code."))

        user = otp.user_id
        if not user or not user.active or not user._is_internal():
            raise AccessDenied(_("This account can no longer sign in here."))
        otp.write({"state": "verified"})

        return self._tablet_issue_key(user)

    # ── public flow: email/login + password ───────────────────────────────────
    @api.model
    def tablet_password_login(self, login, password):
        """Check an internal user's Odoo password and mint an API key for them.

        Accepts the user's login or, when it differs, their email. Goes through
        ``res.users._login`` so Odoo's failed-login cooldown and any auth
        overrides (LDAP, …) still apply.
        """
        if not self._tablet_enabled():
            raise UserError(_("Tablet login is disabled."))
        login = (login or "").strip()
        if not login or not password:
            raise UserError(_("Enter your email and password."))

        Users = self.env["res.users"].sudo()
        if not Users.search_count(Users._get_login_domain(login)):
            # Login is often the email already; otherwise fall back to the
            # single internal user carrying that email address.
            by_email = Users.search([("email", "=ilike", login)]).filtered(
                lambda u: u.active and u._is_internal()
            )
            if len(by_email) == 1:
                login = by_email.login

        denied = AccessDenied(_("Incorrect email or password."))
        try:
            auth_info = Users._login(
                {"type": "password", "login": login, "password": password},
                user_agent_env={"interactive": False},
            )
        except AccessDenied:
            raise denied from None

        user = Users.browse(auth_info["uid"])
        if not user.active or not user._is_internal():
            raise denied
        if user._mfa_type():
            raise AccessDenied(_(
                "Two-factor authentication is enabled on this account. Sign in "
                "with a mobile OTP or an API key instead."
            ))
        return self._tablet_issue_key(user)

    # ── shared: mint the API key returned to the app ─────────────────────────
    @api.model
    def _tablet_issue_key(self, user):
        # Mint a persistent, full-scope key *for the resolved user*. ``_generate``
        # keys ``self.env.user``, and a no-expiration key needs a system/sudo env.
        api_key = self.env["res.users.apikeys"].with_user(user).sudo()._generate(
            None, API_KEY_NAME, False,
        )
        _logger.info("cc_textile_tablet_auth: issued tablet API key for %s (#%s)", user.login, user.id)
        return {
            "ok": True,
            "api_key": api_key,
            "username": user.login,
            "name": user.name,
            "uid": user.id,
        }
