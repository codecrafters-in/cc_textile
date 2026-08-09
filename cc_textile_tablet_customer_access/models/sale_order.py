from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

# Offered in the app's duration picker. The configured default is merged in, so a
# shop running 45-minute previews still gets its own value as a one-tap option.
TRIAL_DURATION_PRESETS = (30, 60, 120, 360, 1440, 4320, 10080)


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # ------------------------------------------------------------------
    # Payload
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_tablet_trial_durations(self, default_minutes):
        Partner = self.env["res.partner"]
        minutes = sorted({*TRIAL_DURATION_PRESETS, int(default_minutes or 0)} - {0})
        return [
            {"minutes": value, "label": Partner._cc_textile_trial_duration_label(value)}
            for value in minutes
        ]

    @api.model
    def _cc_textile_tablet_access_payload(self, partner):
        """Everything the app's Website Access card renders, in one round trip."""
        Partner = self.env["res.partner"]
        now = fields.Datetime.now()
        # Visibility and pricing resolve through the commercial partner, so that
        # is where the trial lives -- read it from there, not from the contact.
        target = partner._cc_textile_trial_target()
        website = self._cc_textile_tablet_default_website()

        user = self._cc_textile_tablet_portal_user(partner)
        e164 = partner._cc_textile_login_phone()
        login_reason = partner.cc_textile_portal_login_blocking_reason()

        expires = target.cc_textile_trial_expires_at
        trial_active = target.cc_textile_trial_is_active()
        seconds_left = (expires - now).total_seconds() if (expires and trial_active) else 0
        trial_reason = target.cc_textile_trial_blocking_reason()
        trial_type = target.cc_textile_customer_type_id

        duration = Partner._cc_textile_trial_duration_minutes()
        # Pre-select what a reviewer would pick by hand: the type the customer
        # declared, else the one already on the record, else the configured
        # default. Without a type the trial shop renders empty.
        suggested = (
            partner._cc_textile_customer_type_from_business_type()
            or partner.cc_textile_customer_type_id
            or Partner._cc_textile_trial_default_customer_type()
        )
        return {
            "partner_id": partner.id,
            "name": partner.display_name,
            "approval_state": partner.cc_textile_approval_state,
            "fully_approved": partner.cc_textile_is_fully_approved(),
            "shop_url": f"{website.get_base_url()}/shop" if website else "",
            "login": {
                "exists": bool(user),
                "id": user.id if user else False,
                "login": user.login if user else "",
                "active": bool(user.active) if user else False,
                "created_on": fields.Datetime.to_string(user.create_date) if user else False,
                "phone_e164": e164 or "",
                "expected_login": f"whatsapp:{e164}" if e164 else "",
                "can_create": bool(not user and not login_reason),
                "blocking_reason": "" if user else login_reason,
            },
            "trial": {
                "active": trial_active,
                # An approved customer keeps full access even with a trial stamp
                # still on the record; only a previewing one is browse-only.
                "browse_only": partner.cc_textile_trial_is_browse_only(),
                "expires_at": fields.Datetime.to_string(expires) if expires else False,
                "expires_at_display": target._cc_textile_trial_ends_label(expires) if expires else "",
                "seconds_left": max(int(seconds_left), 0),
                "started_at": fields.Datetime.to_string(target.cc_textile_trial_started_at)
                if target.cc_textile_trial_started_at else False,
                "ended_at": fields.Datetime.to_string(target.cc_textile_trial_ended_at)
                if target.cc_textile_trial_ended_at else False,
                "count": target.cc_textile_trial_count,
                "max_count": Partner._cc_textile_trial_max_count(),
                "customer_type": {
                    "id": trial_type.id,
                    "name": trial_type.display_name,
                } if trial_type else False,
                "can_grant": not trial_reason,
                "blocking_reason": trial_reason,
                "notice": website.cc_textile_trial_notice() if website else "",
            },
            "config": {
                "duration_minutes": duration,
                "durations": self._cc_textile_tablet_trial_durations(duration),
                "suggested_customer_type_id": suggested.id if suggested else False,
                "max_trials": Partner._cc_textile_trial_max_count(),
                "cooldown_days": Partner._cc_textile_trial_cooldown_days(),
                "contact_phone": Partner._cc_textile_trial_contact_phone(),
                "whatsapp_available": self._cc_textile_tablet_whatsapp_available(),
            },
        }

    @api.model
    def _cc_textile_tablet_portal_user(self, partner):
        users = partner._cc_textile_portal_users()
        return users[0] if users else self.env["res.users"]

    def _cc_textile_tablet_customer_detail_payload(self, partner):
        payload = super()._cc_textile_tablet_customer_detail_payload(partner)
        payload["access"] = self._cc_textile_tablet_access_payload(partner)
        return payload

    @api.model
    def _cc_textile_tablet_partner_payload(self, partner):
        payload = super()._cc_textile_tablet_partner_payload(partner)
        if not partner:
            return payload
        # Two flags only -- the list rows badge them, the detail screen loads the
        # full access block.
        payload["trial_active"] = partner._cc_textile_trial_target().cc_textile_trial_is_active()
        payload["has_login"] = bool(partner._cc_textile_portal_users())
        return payload

    # ------------------------------------------------------------------
    # Tablet RPC
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_tablet_access_partner(self, partner_id):
        """Resolve the customer, refusing callers who may not open shop access.

        Creating a login and granting a trial both run as sudo, so the gate is
        here rather than on the record rules they bypass.
        """
        if not self.env.user._is_internal():
            raise AccessError(_("Only staff accounts can manage customer website access."))
        partner = self.env["res.partner"].browse(int(partner_id or 0)).exists()
        if not partner:
            raise UserError(_("Customer not found."))
        return partner

    @api.model
    def cc_textile_tablet_customer_access(self, partner_id):
        return self._cc_textile_tablet_access_payload(
            self._cc_textile_tablet_access_partner(partner_id)
        )

    @api.model
    def cc_textile_tablet_create_portal_user(self, partner_id, phone=False):
        """Give the customer a website login they can sign into right away."""
        partner = self._cc_textile_tablet_access_partner(partner_id)
        partner.cc_textile_create_portal_user(phone=phone or False)
        return self._cc_textile_tablet_access_payload(partner)

    @api.model
    def cc_textile_tablet_set_portal_user_active(self, partner_id, active=True):
        partner = self._cc_textile_tablet_access_partner(partner_id)
        partner.cc_textile_set_portal_user_active(bool(active))
        return self._cc_textile_tablet_access_payload(partner)

    @api.model
    def cc_textile_tablet_grant_trial(
        self, partner_id, customer_type_id=False, minutes=False, notify=True, create_user=True
    ):
        """Open the shop for a fixed window, browse-only.

        The login is created first when there is none: a preview the customer
        cannot sign into is worth nothing, and creating it afterwards would risk
        leaving a trial running against an account with no way in.
        """
        partner = self._cc_textile_tablet_access_partner(partner_id)
        customer_type = self.env["cc.textile.customer.type"]
        if customer_type_id:
            customer_type = customer_type.browse(int(customer_type_id)).exists()
            if not customer_type:
                raise UserError(_("That customer type no longer exists."))
        minutes = int(minutes or 0)
        if minutes < 0:
            raise UserError(_("Enter a trial duration of at least one minute."))
        # Fail on the blocking reason before creating an account for a customer
        # who cannot be given a trial anyway.
        reason = partner._cc_textile_trial_target().cc_textile_trial_blocking_reason()
        if reason:
            raise UserError(reason)
        if create_user and not partner._cc_textile_portal_users():
            partner.cc_textile_create_portal_user()
        partner.cc_textile_grant_trial(
            customer_type=customer_type or None,
            minutes=minutes or None,
            notify=bool(notify),
        )
        return self._cc_textile_tablet_access_payload(partner)

    @api.model
    def cc_textile_tablet_revoke_trial(self, partner_id, notify=True):
        partner = self._cc_textile_tablet_access_partner(partner_id)
        target = partner._cc_textile_trial_target()
        if not target.cc_textile_trial_expires_at:
            raise UserError(_("%s has no trial access to revoke.", partner.display_name))
        target.cc_textile_revoke_trial(expired=False, notify=bool(notify))
        return self._cc_textile_tablet_access_payload(partner)
