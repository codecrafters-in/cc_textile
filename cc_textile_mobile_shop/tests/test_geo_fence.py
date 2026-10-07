from odoo.tests import TransactionCase, tagged

SURAT = {"lat": 21.1702, "lng": 72.8311}
AHMEDABAD = {"lat": 23.0225, "lng": 72.5714}
BHUJ = {"lat": 23.2420, "lng": 69.6669}
RAJKOT = {"lat": 22.3039, "lng": 70.8022}
MUMBAI = {"lat": 19.0760, "lng": 72.8777}
UDAIPUR = {"lat": 24.5854, "lng": 73.7125}
INDORE = {"lat": 22.7196, "lng": 75.8577}


@tagged("post_install", "-at_install")
class TestGeoFence(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fence = cls.env.ref("cc_textile_mobile_shop.geo_fence_gujarat")
        cls.gujarat = cls.env.ref("base.state_in_gj")
        cls.partner = cls.env["res.partner"].create({"name": "Fence Customer", "state_id": cls.gujarat.id})
        cls.Fence = cls.env["cc.textile.geo.fence"]

    def test_gujarat_cities_inside(self):
        for point in (SURAT, AHMEDABAD, BHUJ, RAJKOT):
            self.assertTrue(self.fence._contains(point["lat"], point["lng"]), point)

    def test_neighbouring_cities_outside(self):
        for point in (MUMBAI, UDAIPUR, INDORE):
            self.assertFalse(self.fence._contains(point["lat"], point["lng"]), point)
            self.assertGreater(self.fence._distance_outside_km(point["lat"], point["lng"]), self.fence.tolerance_km)

    def test_partner_evaluation(self):
        ok = self.Fence._evaluate_partner_location(self.partner, SURAT)
        self.assertTrue(ok["ok"])
        outside = self.Fence._evaluate_partner_location(self.partner, MUMBAI)
        self.assertEqual(outside["code"], "geo_outside")
        missing = self.Fence._evaluate_partner_location(self.partner, None)
        self.assertEqual(missing["code"], "geo_required")
        mocked = self.Fence._evaluate_partner_location(self.partner, dict(SURAT, mocked=True))
        self.assertEqual(mocked["code"], "geo_mocked")

    def test_unfenced_state_not_restricted(self):
        partner = self.env["res.partner"].create({"name": "MH", "state_id": self.env.ref("base.state_in_mh").id})
        self.assertFalse(self.Fence._location_required(partner))
        self.assertTrue(self.Fence._evaluate_partner_location(partner, None)["ok"])
        self.assertTrue(self.Fence._evaluate_partner_location(partner, MUMBAI)["ok"])

    def test_commercial_partner_state_wins(self):
        company = self.env["res.partner"].create({"name": "Shop", "is_company": True, "state_id": self.gujarat.id})
        contact = self.env["res.partner"].create({"name": "Staff", "parent_id": company.id})
        self.assertEqual(self.Fence._fence_for_partner(contact), self.fence)

    def test_archived_fence_releases_state(self):
        self.fence.active = False
        self.assertTrue(self.Fence._evaluate_partner_location(self.partner, MUMBAI)["ok"])

    def test_invalid_geojson_rejected(self):
        with self.assertRaises(Exception):
            self.Fence.create({"name": "Bad", "state_id": self.env.ref("base.state_in_mh").id, "polygon_geojson": "{}"})
