from odoo import api, fields, models

EVENT_TYPES = [
    ("login", "Signed in"),
    ("login_blocked", "Sign-in blocked (location)"),
    ("geo_blocked", "Blocked while browsing (location)"),
    ("screenshot", "Screenshot attempt"),
    ("screen_record", "Screen recording"),
    ("logout", "Signed out"),
]


class CCTextileMobileEvent(models.Model):
    """Audit trail for the things the office wants to see after the fact:
    who was refused for being outside their state, and who tried to capture
    the catalogue."""

    _name = "cc.textile.mobile.event"
    _description = "Mobile Shop Event"
    _order = "id desc"

    event_type = fields.Selection(EVENT_TYPES, required=True, readonly=True, index=True)
    session_id = fields.Many2one("cc.textile.mobile.session", readonly=True, ondelete="set null", index=True)
    partner_id = fields.Many2one("res.partner", readonly=True, ondelete="cascade", index=True)
    phone = fields.Char(readonly=True)
    geo_lat = fields.Float("Latitude", digits=(10, 6), readonly=True)
    geo_lng = fields.Float("Longitude", digits=(10, 6), readonly=True)
    geo_region = fields.Char("Reported Region", readonly=True)
    distance_km = fields.Float("Outside by (km)", readonly=True)
    screen = fields.Char(readonly=True, help="App screen the event happened on.")
    note = fields.Char(readonly=True)
    geo_map_url = fields.Char(compute="_compute_geo_map_url", string="Map")

    @api.depends("geo_lat", "geo_lng")
    def _compute_geo_map_url(self):
        for event in self:
            event.geo_map_url = (
                "https://www.google.com/maps?q=%s,%s" % (event.geo_lat, event.geo_lng)
                if event.geo_lat or event.geo_lng else False
            )

    @api.model
    def _log(self, event_type, partner=None, session=None, geo_result=None, **extra):
        geo = (geo_result or {}).get("geo") or {}
        partner = partner or (session.partner_id if session else self.env["res.partner"])
        return self.sudo().create({
            "event_type": event_type,
            "session_id": session.id if session else False,
            "partner_id": partner.id if partner else False,
            "geo_lat": geo.get("lat") or 0.0,
            "geo_lng": geo.get("lng") or 0.0,
            "geo_region": geo.get("region") or False,
            "distance_km": (geo_result or {}).get("distance_km") or 0.0,
            **{key: value for key, value in extra.items() if key in ("phone", "screen", "note")},
        })

    @api.autovacuum
    def _gc_events(self):
        days = int(self.env["ir.config_parameter"].sudo().get_param("cc_textile_mobile_shop.event_retention_days", 180) or 180)
        cutoff = fields.Datetime.subtract(fields.Datetime.now(), days=days)
        self.sudo().search([("create_date", "<", cutoff)]).unlink()
