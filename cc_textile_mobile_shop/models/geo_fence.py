import json
import math

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

EARTH_RADIUS_KM = 6371.0088


def _param_bool(env, key, default):
    value = env["ir.config_parameter"].sudo().get_param("cc_textile_mobile_shop.%s" % key)
    if value in (None, False, ""):
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on", "t")


def _point_in_ring(lng, lat, ring):
    """Ray casting on one closed ring of [lng, lat] pairs."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat):
            x_cross = (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi
            if lng < x_cross:
                inside = not inside
        j = i
    return inside


def _segment_distance_km(lng, lat, a, b):
    """Distance from a point to a segment, on a local equirectangular plane.

    Good to well under a kilometre at state scale, which is all the border
    tolerance needs.
    """
    k = math.cos(math.radians(lat))
    px, py = lng * k, lat
    ax, ay = a[0] * k, a[1]
    bx, by = b[0] * k, b[1]
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    t = 0.0 if not length_sq else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    cx, cy = ax + t * dx, ay + t * dy
    return math.radians(math.hypot(px - cx, py - cy)) * EARTH_RADIUS_KM


class CCTextileGeoFence(models.Model):
    """Where customers of one state are allowed to use the mobile shop from.

    A customer whose (commercial) contact is in a state that has an active
    fence can only sign in and browse while their phone reports a location
    inside it. States without a fence are not restricted.
    """

    _name = "cc.textile.geo.fence"
    _description = "Mobile Shop Geo Fence"
    _order = "state_id"

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    state_id = fields.Many2one("res.country.state", required=True, ondelete="cascade", index=True)
    country_id = fields.Many2one(related="state_id.country_id", store=True)
    polygon_geojson = fields.Text(
        string="Boundary (GeoJSON)",
        required=True,
        help="A GeoJSON Polygon or MultiPolygon (or a Feature wrapping one). "
        "Coordinates are [longitude, latitude]. Paste an official boundary for "
        "exact borders; the shipped outline is an approximation.",
    )
    tolerance_km = fields.Float(
        string="Border Tolerance (km)",
        default=5.0,
        help="Accept fixes this far outside the boundary, to absorb GPS error "
        "and an approximate outline. 0 means exact.",
    )
    blocked_message = fields.Char(
        translate=True,
        help="Shown to the customer when they try to use the app from outside. "
        "Leave empty for the default message.",
    )
    vertex_count = fields.Integer(compute="_compute_vertex_count")

    _state_unique = models.Constraint("UNIQUE(state_id)", "A state can only have one geo fence.")

    @api.depends("polygon_geojson")
    def _compute_vertex_count(self):
        for fence in self:
            try:
                fence.vertex_count = sum(len(ring) for polygon in fence._polygons() for ring in polygon)
            except ValidationError:
                fence.vertex_count = 0

    @api.constrains("polygon_geojson")
    def _check_polygon_geojson(self):
        for fence in self:
            fence._polygons()

    def _polygons(self):
        """The boundary as a list of polygons, each a list of rings."""
        self.ensure_one()
        try:
            data = json.loads(self.polygon_geojson or "")
        except ValueError as err:
            raise ValidationError(_("The boundary is not valid JSON: %s", err)) from err
        if data.get("type") == "FeatureCollection":
            features = data.get("features") or []
            data = features[0].get("geometry") if features else {}
        elif data.get("type") == "Feature":
            data = data.get("geometry") or {}
        kind = data.get("type")
        coordinates = data.get("coordinates") or []
        if kind == "Polygon":
            polygons = [coordinates]
        elif kind == "MultiPolygon":
            polygons = coordinates
        else:
            raise ValidationError(_("The boundary must be a GeoJSON Polygon or MultiPolygon."))
        for polygon in polygons:
            if not polygon or any(len(ring) < 4 for ring in polygon):
                raise ValidationError(_("Every boundary ring needs at least 4 points."))
        return polygons

    def _contains(self, lat, lng):
        """True when the point is inside the boundary (holes respected)."""
        self.ensure_one()
        for polygon in self._polygons():
            outer, holes = polygon[0], polygon[1:]
            if _point_in_ring(lng, lat, outer) and not any(_point_in_ring(lng, lat, hole) for hole in holes):
                return True
        return False

    def _distance_outside_km(self, lat, lng):
        """0 inside the boundary, otherwise the distance to its nearest edge."""
        self.ensure_one()
        if self._contains(lat, lng):
            return 0.0
        best = float("inf")
        for polygon in self._polygons():
            for ring in polygon:
                for index in range(len(ring) - 1):
                    best = min(best, _segment_distance_km(lng, lat, ring[index], ring[index + 1]))
        return best

    @api.model
    def _partner_state(self, partner):
        partner = partner.sudo()
        return partner.commercial_partner_id.state_id or partner.state_id

    @api.model
    def _fence_for_partner(self, partner):
        state = self._partner_state(partner)
        if not state:
            return self.browse()
        return self.sudo().search([("state_id", "=", state.id)], limit=1)

    @api.model
    def _location_required(self, partner):
        return bool(self._fence_for_partner(partner)) or _param_bool(self.env, "require_location_for_all", False)

    @api.model
    def _parse_geo(self, geo):
        """Normalise the app's location payload, or None when unusable."""
        if not isinstance(geo, dict):
            return None
        try:
            lat = float(geo.get("lat"))
            lng = float(geo.get("lng"))
        except (TypeError, ValueError):
            return None
        if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
            return None
        try:
            accuracy = float(geo.get("accuracy") or 0.0)
        except (TypeError, ValueError):
            accuracy = 0.0
        return {
            "lat": lat,
            "lng": lng,
            "accuracy": accuracy,
            "mocked": bool(geo.get("mocked")),
            "region": (str(geo.get("region") or "").strip())[:120],
            "city": (str(geo.get("city") or "").strip())[:120],
        }

    @api.model
    def _evaluate_partner_location(self, partner, geo):
        """Decide whether ``partner`` may use the shop from ``geo``.

        Returns ``{ok, code, message, geo, distance_km}``. ``code`` is one of
        ``ok`` / ``geo_required`` / ``geo_mocked`` / ``geo_outside`` and is what
        the app switches its blocking screen on.
        """
        fence = self._fence_for_partner(partner)
        parsed = self._parse_geo(geo)
        required = bool(fence) or _param_bool(self.env, "require_location_for_all", False)
        result = {"ok": True, "code": "ok", "message": "", "geo": parsed, "distance_km": 0.0}
        if not parsed:
            if required:
                result.update(ok=False, code="geo_required", message=_(
                    "Turn on location for the app to continue. We need it to confirm "
                    "you are shopping from your registered state."
                ))
            return result
        if parsed["mocked"] and _param_bool(self.env, "block_mock_location", True):
            result.update(ok=False, code="geo_mocked", message=_(
                "A mock / fake location app is active on this phone. Turn it off to continue."
            ))
            return result
        if fence:
            distance = fence._distance_outside_km(parsed["lat"], parsed["lng"])
            result["distance_km"] = round(distance, 2)
            if distance > (fence.tolerance_km or 0.0):
                result.update(ok=False, code="geo_outside", message=fence.blocked_message or _(
                    "Your account is registered in %(state)s. You can only use the "
                    "shop from inside %(state)s.",
                    state=fence.state_id.name,
                ))
        return result
