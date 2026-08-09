import logging
import secrets

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# The website signs customers in with a WhatsApp code, and
# ``cc.textile.whatsapp.login.otp._create_portal_user`` mints the login as
# ``whatsapp:<E.164>``. An account created here has to use the very same shape
# or the customer's code would never resolve to it.
LOGIN_PREFIX = "whatsapp:"


class ResPartner(models.Model):
    _inherit = "res.partner"

    # ------------------------------------------------------------------
    # Website login
    # ------------------------------------------------------------------

    def _cc_textile_login_phone(self, phone=False):
        """E.164 number this customer would sign in with, or ``False``."""
        self.ensure_one()
        raw = phone or self.phone or (self.mobile if "mobile" in self._fields else "")
        return self.env["cc.textile.whatsapp.login.otp"].sudo().normalize_phone(raw)

    def _cc_textile_portal_users(self):
        """Customer login accounts on this contact -- never internal staff.

        Searched rather than read off ``user_ids`` so a disabled login is still
        found: ``user_ids`` hides archived users, and the app needs to offer
        "enable" instead of silently creating a second account.
        """
        self.ensure_one()
        users = self.env["res.users"].sudo().with_context(active_test=False).search(
            [("partner_id", "=", self.id)]
        )
        return users.filtered(lambda user: not user._is_internal())

    def _cc_textile_login_conflict(self, e164):
        """Why this number cannot become a login here, or ``''``.

        WhatsApp sign-in refuses a number that resolves to more than one contact
        or account, so creating a login on a shared number would lock both
        customers out rather than let one in.
        """
        self.ensure_one()
        others = self.env["res.partner"].sudo().search([
            ("phone_sanitized", "=", e164),
            ("id", "!=", self.id),
        ])
        # A child contact of the same customer is not a different customer.
        others = others.filtered(
            lambda p: p.commercial_partner_id != self.commercial_partner_id
        )
        if others:
            return _(
                "%(phone)s already belongs to %(name)s. Give this customer their own "
                "number before creating a login.",
                phone=e164,
                name=others[0].display_name,
            )
        user = self.env["res.users"].sudo().with_context(active_test=False).search(
            [("login", "=", f"{LOGIN_PREFIX}{e164}")], limit=1
        )
        if user and user.partner_id != self:
            return _(
                "The login for %(phone)s is already used by %(name)s.",
                phone=e164,
                name=user.partner_id.display_name,
            )
        return ""

    def cc_textile_portal_login_blocking_reason(self, phone=False):
        """Why a website login cannot be created for this contact, or ``''``."""
        self.ensure_one()
        if self.cc_textile_approval_state == "blocked":
            return _(
                "%s is blocked. Unblock the customer before creating a login.",
                self.display_name,
            )
        e164 = self._cc_textile_login_phone(phone)
        if not e164:
            return _(
                "Add a mobile number to %s first -- the number is the login.",
                self.display_name,
            )
        return self._cc_textile_login_conflict(e164)

    def cc_textile_create_portal_user(self, phone=False):
        """Create (or return) the customer's website login.

        The number is written back in E.164 when it does not already sanitize to
        the login: sign-in looks the customer up by ``phone_sanitized``, so an
        account whose number never sanitizes to its own login would exist but
        never be reachable.
        """
        self.ensure_one()
        existing = self._cc_textile_portal_users()
        if existing:
            return existing[0]
        reason = self.cc_textile_portal_login_blocking_reason(phone)
        if reason:
            raise UserError(reason)
        e164 = self._cc_textile_login_phone(phone)
        partner_sudo = self.sudo()
        if partner_sudo.phone_sanitized != e164:
            partner_sudo.phone = e164
        values = {
            "login": f"{LOGIN_PREFIX}{e164}",
            "name": self.name or e164,
            "partner_id": self.id,
            "email": self.email or False,
            # Never used: the customer signs in with a WhatsApp code, and a
            # guessable placeholder here would be a password anyone could try.
            "password": secrets.token_urlsafe(32),
        }
        try:
            user = self.env["res.users"].sudo()._signup_create_user(values)
        except ValueError as error:
            # _create_user_from_template raises a bare ValueError when the
            # portal template user is missing or misconfigured.
            _logger.exception("cc_textile_tablet_customer_access: portal user creation failed")
            raise UserError(_(
                "The website login could not be created: %s. Check the portal "
                "template user in Settings.", error,
            )) from error
        self.message_post(body=_(
            "Website login created for %s. The customer signs in on the website "
            "with a WhatsApp code sent to that number.", e164,
        ))
        return user

    def cc_textile_set_portal_user_active(self, active):
        """Turn the customer's website login on or off."""
        self.ensure_one()
        users = self._cc_textile_portal_users()
        if not users:
            raise UserError(_("%s has no website login yet.", self.display_name))
        users.sudo().write({"active": bool(active)})
        self.message_post(
            body=_("Website login enabled.") if active else _("Website login disabled.")
        )
        return users
