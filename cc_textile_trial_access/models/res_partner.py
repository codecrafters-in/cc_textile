import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_datetime

_logger = logging.getLogger(__name__)

PARAM_PREFIX = "cc_textile_trial_access"
DEFAULT_DURATION_MINUTES = 120
DEFAULT_MAX_TRIALS = 1


class ResPartner(models.Model):
    _inherit = "res.partner"

    cc_textile_trial_started_at = fields.Datetime(
        string="Trial Started",
        copy=False,
        readonly=True,
    )
    cc_textile_trial_expires_at = fields.Datetime(
        string="Trial Ends",
        copy=False,
        readonly=True,
        index=True,
        help="Shop access runs until this moment. It is checked on every request, "
        "so access stops exactly here even if the cleanup cron has not run yet.",
    )
    cc_textile_trial_customer_type_id = fields.Many2one(
        "cc.textile.customer.type",
        string="Trial Customer Type",
        copy=False,
        readonly=True,
        help="Customer type this trial introduced. Cleared again when the trial "
        "ends -- unless a reviewer has since chosen a different one.",
    )
    cc_textile_trial_count = fields.Integer(
        string="Trials Granted",
        copy=False,
        readonly=True,
        default=0,
    )
    cc_textile_trial_ended_at = fields.Datetime(
        string="Last Trial Ended",
        copy=False,
        readonly=True,
    )
    cc_textile_trial_active = fields.Boolean(
        string="Trial Active",
        compute="_compute_cc_textile_trial_active",
        search="_search_cc_textile_trial_active",
    )

    @api.depends("cc_textile_trial_expires_at")
    def _compute_cc_textile_trial_active(self):
        """Display/search helper only.

        It is recomputed when the expiry changes, not as the clock ticks past it,
        so a long-lived cache can hold a stale True. Anything that actually grants
        access goes through :meth:`cc_textile_trial_is_active`, which reads the
        clock every time.
        """
        now = fields.Datetime.now()
        for partner in self:
            expires = partner.cc_textile_trial_expires_at
            partner.cc_textile_trial_active = bool(expires and expires > now)

    def _search_cc_textile_trial_active(self, operator, value):
        if operator not in ("=", "!="):
            raise UserError(_("Trial Active can only be searched with = or !=."))
        looking_for_active = bool(value) == (operator == "=")
        now = fields.Datetime.now()
        if looking_for_active:
            return [("cc_textile_trial_expires_at", ">", now)]
        return [
            "|",
            ("cc_textile_trial_expires_at", "=", False),
            ("cc_textile_trial_expires_at", "<=", now),
        ]

    # ------------------------------------------------------------------
    # Access
    # ------------------------------------------------------------------

    def cc_textile_trial_is_active(self):
        """True while this contact is inside a trial window.

        The website gate reads ``user.partner_id`` while product visibility and
        pricing resolve through ``commercial_partner_id``, so a trial granted on
        a company record has to answer for its child contacts as well.
        """
        self.ensure_one()
        now = fields.Datetime.now()
        for partner in self | self.commercial_partner_id:
            expires = partner.cc_textile_trial_expires_at
            if expires and expires > now:
                return True
        return False

    def cc_textile_is_fully_approved(self):
        """The real approval, ignoring any trial.

        Kept separate from :meth:`cc_textile_is_approved_for_shop` because that
        one now also answers True for a trial, and several checks here need to
        tell a vetted customer from a previewing one.
        """
        self.ensure_one()
        commercial = self.commercial_partner_id or self
        return bool(
            commercial.cc_textile_details_submitted
            and commercial.cc_textile_approval_state == "approved"
        )

    def cc_textile_is_approved_for_shop(self):
        # A live trial opens the shop without the customer having submitted B2B
        # details or passed review. Everything downstream of this single method
        # -- the website gate, the portal redirect, the WhatsApp login landing --
        # follows from here, which is why the trial hooks in at this point.
        if super().cc_textile_is_approved_for_shop():
            return True
        return self.cc_textile_trial_is_active()

    def cc_textile_trial_is_browse_only(self):
        """True when this contact may look at the shop but must not order.

        An approved customer is never browse-only, even if an old trial stamp is
        still sitting on the record.
        """
        self.ensure_one()
        if self.cc_textile_is_fully_approved():
            return False
        return self.cc_textile_trial_is_active()

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    @api.model
    def _cc_textile_trial_int_param(self, key, default, minimum=1):
        raw = self.env["ir.config_parameter"].sudo().get_param(f"{PARAM_PREFIX}.{key}")
        # get_param answers False when the parameter was never saved, and
        # int(False) is a silent 0 -- which would read as "unlimited trials"
        # rather than falling back to the default. Treat blank as unset.
        if raw in (None, False, ""):
            return default
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return default
        return value if value >= minimum else default

    @api.model
    def _cc_textile_trial_duration_minutes(self):
        return self._cc_textile_trial_int_param(
            "duration_minutes", DEFAULT_DURATION_MINUTES, minimum=1
        )

    @api.model
    def _cc_textile_trial_max_count(self):
        """How many trials one contact may ever get. ``0`` means unlimited."""
        return self._cc_textile_trial_int_param("max_trials", DEFAULT_MAX_TRIALS, minimum=0)

    @api.model
    def _cc_textile_trial_cooldown_days(self):
        return self._cc_textile_trial_int_param("cooldown_days", 0, minimum=0)

    @api.model
    def _cc_textile_trial_contact_phone(self):
        """Number the trial customer is told to call for ordering access.

        Falls back to the company's own phone: the setting is easy to leave
        empty, and both WhatsApp templates carry this number as a variable --
        WhatsApp rejects a message with a blank one.
        """
        param = self.env["ir.config_parameter"].sudo().get_param(f"{PARAM_PREFIX}.contact_phone")
        phone = (param or "").strip()
        if phone:
            return phone
        return (self.env.company.phone or "").strip()

    @api.model
    def _cc_textile_trial_default_customer_type(self):
        raw = self.env["ir.config_parameter"].sudo().get_param(
            f"{PARAM_PREFIX}.default_customer_type_id"
        )
        if raw in (None, False, ""):
            return self.env["cc.textile.customer.type"]
        try:
            type_id = int(raw)
        except (TypeError, ValueError):
            return self.env["cc.textile.customer.type"]
        return self.env["cc.textile.customer.type"].sudo().browse(type_id).exists()

    # ------------------------------------------------------------------
    # Grant / revoke
    # ------------------------------------------------------------------

    def _cc_textile_trial_ends_label(self, value):
        """End time in the customer's own timezone.

        Datetimes are stored in UTC, so sending the raw value would tell an
        Indian customer their preview ends five and a half hours before it does.
        The explicit day-month format avoids the locale's short format rendering
        as 07/30/2026 for a customer who reads dates day-first.
        """
        self.ensure_one()
        tz = self.tz or self.env.user.tz or self.env.company.partner_id.tz or "UTC"
        return format_datetime(self.env, value, tz=tz, dt_format="d MMM, h:mm a")

    @api.model
    def _cc_textile_trial_duration_label(self, minutes):
        """"45 minutes" / "2 hours" / "3 days" -- raw minutes reads badly past an hour."""
        if minutes and minutes % (24 * 60) == 0:
            days = minutes // (24 * 60)
            return _("1 day") if days == 1 else _("%s days", days)
        if minutes and minutes % 60 == 0:
            hours = minutes // 60
            return _("1 hour") if hours == 1 else _("%s hours", hours)
        return _("1 minute") if minutes == 1 else _("%s minutes", minutes)

    def _cc_textile_trial_target(self):
        """The record a trial is stored on.

        Product visibility and pricing both resolve through the commercial
        partner, so that is where the trial has to sit for the customer to
        actually see anything in the shop.
        """
        self.ensure_one()
        return self.commercial_partner_id or self

    def cc_textile_trial_blocking_reason(self):
        """Why this contact cannot be granted a trial right now, or ``''``."""
        self.ensure_one()
        target = self._cc_textile_trial_target()
        if target.cc_textile_approval_state == "blocked":
            return _(
                "%s is blocked. Unblock the customer before granting trial access.",
                target.display_name,
            )
        if target.cc_textile_is_fully_approved():
            return _(
                "%s is already approved and has full shop access.", target.display_name
            )
        if target.cc_textile_trial_is_active():
            return _(
                "%(name)s already has trial access running until %(ends)s.",
                name=target.display_name,
                ends=fields.Datetime.to_string(target.cc_textile_trial_expires_at),
            )
        max_count = self._cc_textile_trial_max_count()
        if max_count and target.cc_textile_trial_count >= max_count:
            return _(
                "%(name)s has already used %(used)s of %(max)s allowed trial(s). "
                "Raise the limit in Settings or approve the customer instead.",
                name=target.display_name,
                used=target.cc_textile_trial_count,
                max=max_count,
            )
        cooldown = self._cc_textile_trial_cooldown_days()
        if cooldown and target.cc_textile_trial_ended_at:
            available_from = target.cc_textile_trial_ended_at + timedelta(days=cooldown)
            if available_from > fields.Datetime.now():
                return _(
                    "%(name)s can be given another trial from %(date)s.",
                    name=target.display_name,
                    date=fields.Datetime.to_string(available_from),
                )
        return ""

    def cc_textile_grant_trial(self, customer_type=None, minutes=None, notify=True):
        """Open the shop for these contacts for a fixed window.

        ``customer_type`` decides which products the visitor sees and at which
        prices -- with no customer type the shop renders empty, so it is
        required rather than optional.
        """
        customer_type = customer_type or self._cc_textile_trial_default_customer_type()
        minutes = minutes or self._cc_textile_trial_duration_minutes()
        if not customer_type:
            raise UserError(_(
                "Select a customer type. It decides which products and prices the "
                "trial customer sees -- without one the shop shows nothing."
            ))
        now = fields.Datetime.now()
        expires_at = now + timedelta(minutes=minutes)
        granted = self.browse()
        for partner in self:
            target = partner._cc_textile_trial_target()
            reason = target.cc_textile_trial_blocking_reason()
            if reason:
                raise UserError(reason)
            values = {
                "cc_textile_trial_started_at": now,
                "cc_textile_trial_expires_at": expires_at,
                "cc_textile_trial_count": target.cc_textile_trial_count + 1,
            }
            # Only remember the type when the trial is the one introducing it, so
            # expiry can never clear a type a reviewer had already chosen.
            if target.cc_textile_customer_type_id != customer_type:
                values["cc_textile_customer_type_id"] = customer_type.id
                values["cc_textile_trial_customer_type_id"] = customer_type.id
            # write() on res.partner applies the customer type's pricelist.
            target.write(values)
            target.message_post(body=_(
                "Trial shop access granted for %(minutes)s minutes (until %(ends)s) "
                "as %(type)s. Browsing only -- ordering stays disabled.",
                minutes=minutes,
                ends=fields.Datetime.to_string(expires_at),
                type=customer_type.display_name,
            ))
            if notify:
                target._cc_textile_send_whatsapp("trial_started", values={
                    "duration": self._cc_textile_trial_duration_label(minutes),
                    "ends_at": target._cc_textile_trial_ends_label(expires_at),
                    "contact_phone": self._cc_textile_trial_contact_phone(),
                })
            granted |= target
        return granted

    def action_cc_textile_open_trial_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Grant Trial Access"),
            "res_model": "cc.textile.trial.grant.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "active_model": "res.partner",
                "active_id": self.id,
                "active_ids": self.ids,
            },
        }

    def action_cc_textile_revoke_trial(self):
        return self.cc_textile_revoke_trial(expired=False)

    def cc_textile_revoke_trial(self, expired=True, notify=True):
        """End the trial and put the contact back in the approval queue.

        Back to *pending*, never *rejected*: the trial is a preview and the next
        step is a real approval, so the customer stays in the funnel.
        """
        now = fields.Datetime.now()
        for partner in self:
            if not partner.cc_textile_trial_expires_at:
                continue
            values = {
                "cc_textile_trial_expires_at": False,
                "cc_textile_trial_ended_at": now,
                "cc_textile_trial_customer_type_id": False,
            }
            if partner.cc_textile_approval_state != "approved":
                values["cc_textile_approval_state"] = "pending"
            # Give back the type the trial introduced -- but not when the customer
            # has since been approved on it, or approving during the preview would
            # leave them approved with no customer type and an empty shop.
            trial_type = partner.cc_textile_trial_customer_type_id
            if (
                trial_type
                and partner.cc_textile_customer_type_id == trial_type
                and not partner.cc_textile_is_fully_approved()
            ):
                values["cc_textile_customer_type_id"] = False
            partner.write(values)
            partner.message_post(body=(
                _("Trial shop access expired.") if expired
                else _("Trial shop access revoked.")
            ))
            if notify:
                partner._cc_textile_send_whatsapp("trial_ended", values={
                    "contact_phone": self._cc_textile_trial_contact_phone(),
                })
        return True

    @api.model
    def _cc_textile_cron_expire_trials(self):
        """Tidy up trials whose window has passed.

        Access itself already stopped the moment ``cc_textile_trial_expires_at``
        went by -- that is checked per request -- so this only resets the state,
        clears the trial customer type and tells the customer the preview ended.
        A late or skipped cron run therefore delays the follow-up, never the
        revocation.
        """
        expired = self.sudo().search([
            ("cc_textile_trial_expires_at", "!=", False),
            ("cc_textile_trial_expires_at", "<=", fields.Datetime.now()),
        ])
        if expired:
            _logger.info(
                "cc_textile_trial_access: expiring %s trial(s): %s",
                len(expired), expired.ids,
            )
            expired.cc_textile_revoke_trial(expired=True)
        return True
