import hashlib
import secrets
from datetime import timedelta

from odoo import _, api, fields, models

TOKEN_PREFIX = "fbx_"


def _hash_token(token):
    return hashlib.sha256((token or "").encode()).hexdigest()


class CCTextileMobileSession(models.Model):
    """One signed-in customer device.

    The app holds a random bearer token; only its hash is stored. Every shop
    call resolves the session from it (see ``ir.http._auth_method_fabtoryx_shop``)
    and is refused once the session is revoked, expired, or its last location
    fix is too old / outside the customer's geo fence.
    """

    _name = "cc.textile.mobile.session"
    _description = "Mobile Shop Session"
    _order = "last_seen_at desc, id desc"
    _rec_name = "partner_id"

    token_hash = fields.Char(required=True, index=True, readonly=True, copy=False)
    user_id = fields.Many2one("res.users", required=True, readonly=True, ondelete="cascade", index=True)
    partner_id = fields.Many2one("res.partner", required=True, readonly=True, ondelete="cascade", index=True)
    state_id = fields.Many2one(related="partner_id.commercial_partner_id.state_id", string="Registered State")
    active = fields.Boolean(default=True, help="Unchecked when the session is revoked or signed out.")
    device_id = fields.Char(readonly=True)
    device_name = fields.Char(readonly=True)
    platform = fields.Char(readonly=True)
    app_version = fields.Char(readonly=True)
    ip_address = fields.Char(readonly=True)
    expires_at = fields.Datetime(required=True, readonly=True)
    last_seen_at = fields.Datetime(readonly=True)
    revoked_reason = fields.Char(readonly=True)

    geo_lat = fields.Float("Latitude", digits=(10, 6), readonly=True)
    geo_lng = fields.Float("Longitude", digits=(10, 6), readonly=True)
    geo_accuracy = fields.Float("Accuracy (m)", readonly=True)
    geo_region = fields.Char("Reported Region", readonly=True)
    geo_city = fields.Char("Reported City", readonly=True)
    geo_checked_at = fields.Datetime("Last Location Check", readonly=True)
    geo_status = fields.Selection(
        [
            ("ok", "Inside / not restricted"),
            ("geo_required", "No location"),
            ("geo_mocked", "Mock location"),
            ("geo_outside", "Outside fence"),
        ],
        readonly=True,
    )
    geo_map_url = fields.Char(compute="_compute_geo_map_url", string="Map")
    event_ids = fields.One2many("cc.textile.mobile.event", "session_id", readonly=True)

    @api.depends("geo_lat", "geo_lng")
    def _compute_geo_map_url(self):
        for session in self:
            session.geo_map_url = (
                "https://www.google.com/maps?q=%s,%s" % (session.geo_lat, session.geo_lng)
                if session.geo_lat or session.geo_lng else False
            )

    # ── config ────────────────────────────────────────────────────────────────
    @api.model
    def _param(self, key, default=False):
        return self.env["ir.config_parameter"].sudo().get_param("cc_textile_mobile_shop.%s" % key, default)

    @api.model
    def _int_param(self, key, default):
        try:
            return int(self._param(key, default))
        except (TypeError, ValueError):
            return default

    @api.model
    def _geo_max_age_minutes(self):
        return max(1, self._int_param("geo_max_age_minutes", 15))

    # ── lifecycle ─────────────────────────────────────────────────────────────
    @api.model
    def _issue(self, user, device=None, geo_result=None, ip=None):
        """Create a session for ``user`` and return ``(session, raw_token)``."""
        device = device if isinstance(device, dict) else {}
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        now = fields.Datetime.now()
        if str(self._param("single_device", "True")).lower() in ("1", "true", "yes", "on"):
            self.sudo().search([("user_id", "=", user.id)])._revoke(_("Signed in on another device"))
        vals = {
            "token_hash": _hash_token(token),
            "user_id": user.id,
            "partner_id": user.partner_id.id,
            "device_id": str(device.get("id") or "")[:128],
            "device_name": str(device.get("name") or "")[:128],
            "platform": str(device.get("platform") or "")[:32],
            "app_version": str(device.get("app_version") or "")[:32],
            "ip_address": ip,
            "expires_at": now + timedelta(days=max(1, self._int_param("session_days", 30))),
            "last_seen_at": now,
        }
        session = self.sudo().create(vals)
        if geo_result:
            session._store_geo(geo_result)
        return session, token

    @api.model
    def _from_token(self, token):
        if not token or not token.startswith(TOKEN_PREFIX):
            return self.browse()
        session = self.sudo().search([("token_hash", "=", _hash_token(token))], limit=1)
        if not session:
            return self.browse()
        if session.expires_at < fields.Datetime.now():
            session._revoke(_("Expired"))
            return self.browse()
        user = session.user_id
        # ``share`` is stored (False for staff): no group lookup on every app call.
        if not user.active or not user.share:
            session._revoke(_("User no longer allowed"))
            return self.browse()
        partner = session.partner_id
        blocked = "blocked" in (
            partner.cc_textile_approval_state,
            partner.commercial_partner_id.cc_textile_approval_state,
        )
        if blocked:
            session._revoke(_("Customer blocked"))
            return self.browse()
        return session

    def _revoke(self, reason):
        self.filtered("active").sudo().write({"active": False, "revoked_reason": reason})

    def action_revoke(self):
        self._revoke(_("Revoked by %s", self.env.user.name))

    def _touch(self):
        """Throttled last-seen update so every API call is not a write."""
        now = fields.Datetime.now()
        for session in self:
            if not session.last_seen_at or (now - session.last_seen_at) > timedelta(minutes=1):
                session.sudo().write({"last_seen_at": now})

    def _store_geo(self, result):
        self.ensure_one()
        geo = result.get("geo") or {}
        vals = {"geo_status": result.get("code") or "ok", "geo_checked_at": fields.Datetime.now()}
        if geo:
            vals.update({
                "geo_lat": geo["lat"],
                "geo_lng": geo["lng"],
                "geo_accuracy": geo.get("accuracy") or 0.0,
                "geo_region": geo.get("region") or False,
                "geo_city": geo.get("city") or False,
            })
        self.sudo().write(vals)

    def _geo_gate(self):
        """``None`` when shop calls may proceed, otherwise ``(code, message)``."""
        self.ensure_one()
        Fence = self.env["cc.textile.geo.fence"]
        if not Fence._location_required(self.partner_id):
            return None
        if self.geo_status and self.geo_status != "ok":
            evaluation = Fence._evaluate_partner_location(self.partner_id, {
                "lat": self.geo_lat, "lng": self.geo_lng,
            }) if self.geo_status == "geo_outside" else None
            # The fence (or the customer's state) may have changed since the
            # last fix: re-evaluate the stored point before refusing.
            if evaluation and evaluation["ok"]:
                self._store_geo(evaluation)
                return None
            return self.geo_status, _("Location check failed. Open the app again to retry.")
        max_age = timedelta(minutes=self._geo_max_age_minutes())
        if not self.geo_checked_at or fields.Datetime.now() - self.geo_checked_at > max_age:
            return "geo_stale", _("Confirming your location…")
        return None

    @api.autovacuum
    def _gc_sessions(self):
        cutoff = fields.Datetime.now() - timedelta(days=90)
        self.with_context(active_test=False).sudo().search([
            "|", ("expires_at", "<", cutoff), "&", ("active", "=", False), ("write_date", "<", cutoff),
        ]).unlink()
