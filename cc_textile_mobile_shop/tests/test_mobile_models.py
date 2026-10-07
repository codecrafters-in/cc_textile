from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessDenied
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models.mobile_session import _hash_token

SURAT = {"lat": 21.1702, "lng": 72.8311, "region": "Gujarat", "city": "Surat", "accuracy": 12}
MUMBAI = {"lat": 19.0760, "lng": 72.8777}


@tagged("post_install", "-at_install")
class TestMobileShopModels(TransactionCase):
    """Session, event, home-section and geo rules at the model level."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ICP = cls.env["ir.config_parameter"].sudo()
        for key in ("require_location_for_all", "single_device", "block_mock_location",
                    "geo_max_age_minutes", "session_days", "event_retention_days"):
            ICP.set_param("cc_textile_mobile_shop.%s" % key, False)
        cls.ICP = ICP
        cls.fence = cls.env.ref("cc_textile_mobile_shop.geo_fence_gujarat")
        cls.fence.active = True
        cls.Session = cls.env["cc.textile.mobile.session"]
        cls.Event = cls.env["cc.textile.mobile.event"]
        cls.Fence = cls.env["cc.textile.geo.fence"]
        cls.gj_user = new_test_user(cls.env, login="zq_gj_portal", groups="base.group_portal")
        cls.gj_user.partner_id.state_id = cls.env.ref("base.state_in_gj")
        cls.mh_user = new_test_user(cls.env, login="zq_mh_portal", groups="base.group_portal")
        cls.mh_user.partner_id.state_id = cls.env.ref("base.state_in_mh")

    def _issue(self, user=None, geo=SURAT):
        user = user or self.gj_user
        evaluation = self.Fence._evaluate_partner_location(user.partner_id, geo)
        return self.Session._issue(user, device={"id": "d1", "name": "Phone", "platform": "ios"}, geo_result=evaluation, ip="10.0.0.1")

    # ── session issue / lookup ────────────────────────────────────────────────
    def test_issue_stores_only_the_hash(self):
        session, token = self._issue()
        self.assertTrue(token.startswith("fbx_"))
        self.assertEqual(session.token_hash, _hash_token(token))
        self.assertNotIn(token, session.token_hash)
        self.assertEqual((session.device_id, session.platform, session.ip_address), ("d1", "ios", "10.0.0.1"))
        self.assertEqual(session.geo_status, "ok")
        self.assertAlmostEqual(session.geo_lat, SURAT["lat"], places=4)
        self.assertEqual(session.geo_accuracy, 12)
        self.assertEqual(self.Session._from_token(token), session)

    def test_session_length_setting(self):
        session, _token = self._issue()
        self.assertAlmostEqual((session.expires_at - fields.Datetime.now()).days, 29, delta=1)
        self.ICP.set_param("cc_textile_mobile_shop.session_days", "7")
        session, _token = self._issue()
        self.assertAlmostEqual((session.expires_at - fields.Datetime.now()).days, 6, delta=1)
        self.ICP.set_param("cc_textile_mobile_shop.session_days", "nonsense")
        session, _token = self._issue()
        self.assertAlmostEqual((session.expires_at - fields.Datetime.now()).days, 29, delta=1)

    def test_single_device_setting(self):
        first, _t = self._issue()
        second, _t = self._issue()
        self.assertFalse(first.active)
        self.assertTrue(second.active)
        self.ICP.set_param("cc_textile_mobile_shop.single_device", "False")
        third, _t = self._issue()
        self.assertTrue(second.active and third.active)
        # another customer's sessions are never touched
        other, _t = self._issue(self.mh_user, geo=None)
        self.assertTrue(third.active and other.active)

    def test_from_token_rejects(self):
        self.assertFalse(self.Session._from_token(""))
        self.assertFalse(self.Session._from_token("not_a_token"))
        self.assertFalse(self.Session._from_token("fbx_unknown"))

        session, token = self._issue()
        session.expires_at = fields.Datetime.now() - timedelta(seconds=1)
        self.assertFalse(self.Session._from_token(token))
        self.assertEqual((session.active, session.revoked_reason), (False, "Expired"))

        session, token = self._issue()
        self.gj_user.active = False
        self.assertFalse(self.Session._from_token(token))
        self.assertEqual(session.revoked_reason, "User no longer allowed")
        self.gj_user.active = True

        session, token = self._issue()
        self.gj_user.group_ids = [(6, 0, self.env.ref("base.group_user").ids)]
        self.assertFalse(self.Session._from_token(token))
        self.assertEqual(session.revoked_reason, "User no longer allowed")

    def test_blocked_company_signs_out_its_contacts(self):
        company = self.env["res.partner"].create({"name": "ZQ Blocked Co", "is_company": True})
        self.gj_user.partner_id.parent_id = company
        session, token = self._issue()
        company.cc_textile_approval_state = "blocked"
        self.assertFalse(self.Session._from_token(token))
        self.assertEqual(session.revoked_reason, "Customer blocked")

    def test_revoke_from_backend(self):
        session, token = self._issue()
        session.action_revoke()
        self.assertFalse(session.active)
        self.assertIn("Revoked by", session.revoked_reason)
        self.assertFalse(self.Session._from_token(token))

    def test_touch_is_throttled(self):
        session, _t = self._issue()
        stamp = fields.Datetime.now() - timedelta(seconds=30)
        session.last_seen_at = stamp
        session._touch()
        self.assertEqual(session.last_seen_at, stamp)
        session.last_seen_at = fields.Datetime.now() - timedelta(minutes=5)
        session._touch()
        self.assertGreater(session.last_seen_at, stamp)

    # ── geo gate ──────────────────────────────────────────────────────────────
    def test_geo_gate(self):
        session, _t = self._issue()
        self.assertIsNone(session._geo_gate())
        session.geo_checked_at = fields.Datetime.now() - timedelta(minutes=16)
        self.assertEqual(session._geo_gate()[0], "geo_stale")
        session.geo_checked_at = False
        self.assertEqual(session._geo_gate()[0], "geo_stale")
        session._store_geo(self.Fence._evaluate_partner_location(self.gj_user.partner_id, dict(SURAT, mocked=True)))
        self.assertEqual(session._geo_gate()[0], "geo_mocked")
        session._store_geo(self.Fence._evaluate_partner_location(self.gj_user.partner_id, MUMBAI))
        self.assertEqual(session._geo_gate()[0], "geo_outside")

    def test_geo_gate_unfenced_customer(self):
        session, _t = self._issue(self.mh_user, geo=None)
        session.geo_checked_at = False
        self.assertIsNone(session._geo_gate())

    def test_geo_gate_releases_when_fence_is_widened(self):
        session, _t = self._issue()
        session._store_geo(self.Fence._evaluate_partner_location(self.gj_user.partner_id, MUMBAI))
        self.assertEqual(session._geo_gate()[0], "geo_outside")
        self.fence.tolerance_km = 1000
        self.assertIsNone(session._geo_gate())
        self.assertEqual(session.geo_status, "ok")

    def test_geo_gate_releases_when_customer_moves_state(self):
        session, _t = self._issue()
        session._store_geo(self.Fence._evaluate_partner_location(self.gj_user.partner_id, MUMBAI))
        self.gj_user.partner_id.state_id = self.env.ref("base.state_in_mh")
        self.assertIsNone(session._geo_gate())

    # ── geo rules ─────────────────────────────────────────────────────────────
    def test_mock_location_setting(self):
        mocked_surat = dict(SURAT, mocked=True)
        self.assertEqual(self.Fence._evaluate_partner_location(self.mh_user.partner_id, mocked_surat)["code"], "geo_mocked")
        self.ICP.set_param("cc_textile_mobile_shop.block_mock_location", "False")
        self.assertTrue(self.Fence._evaluate_partner_location(self.gj_user.partner_id, mocked_surat)["ok"])
        # still checked against the fence
        mocked_mumbai = dict(MUMBAI, mocked=True)
        self.assertEqual(self.Fence._evaluate_partner_location(self.gj_user.partner_id, mocked_mumbai)["code"], "geo_outside")

    def test_garbage_location_counts_as_missing(self):
        partner = self.gj_user.partner_id
        for geo in ({"lat": "x", "lng": 72}, {"lat": 0, "lng": 0}, {"lat": 120, "lng": 72}, "21,72", []):
            self.assertEqual(self.Fence._evaluate_partner_location(partner, geo)["code"], "geo_required", geo)

    def test_custom_block_message(self):
        self.fence.blocked_message = "ZQ only inside Gujarat"
        result = self.Fence._evaluate_partner_location(self.gj_user.partner_id, MUMBAI)
        self.assertEqual(result["message"], "ZQ only inside Gujarat")

    def test_require_location_for_everyone(self):
        partner = self.mh_user.partner_id
        self.assertTrue(self.Fence._evaluate_partner_location(partner, None)["ok"])
        self.ICP.set_param("cc_textile_mobile_shop.require_location_for_all", "True")
        self.assertEqual(self.Fence._evaluate_partner_location(partner, None)["code"], "geo_required")
        self.assertTrue(self.Fence._evaluate_partner_location(partner, MUMBAI)["ok"])

    # ── OTP sign-in at model level ────────────────────────────────────────────
    def test_dev_code_validation(self):
        Otp = self.env["cc.textile.whatsapp.login.otp"]
        for value, expected in (("123456", "123456"), (" 4242 ", "4242"), ("12", False), ("abcdef", False),
                                ("123456789", False), ("", False)):
            self.ICP.set_param("cc_textile_mobile_shop.dev_fixed_code", value)
            self.assertEqual(Otp._mobile_dev_code(), expected, value)

    def test_verify_refuses_staff_user(self):
        staff = new_test_user(self.env, login="zq_staff_model", groups="base.group_user")
        Otp = self.env["cc.textile.whatsapp.login.otp"]
        with patch.object(type(Otp), "verify_for_login", lambda self, token, code: (Otp.browse(), staff)):
            with self.assertRaises(AccessDenied):
                Otp.mobile_verify_otp("token", "123456", geo=SURAT)
        self.assertFalse(self.Session.search([("user_id", "=", staff.id)]))

    # ── events ────────────────────────────────────────────────────────────────
    def test_event_log_copies_location(self):
        session, _t = self._issue()
        result = self.Fence._evaluate_partner_location(self.gj_user.partner_id, dict(MUMBAI, region="Maharashtra"))
        event = self.Event._log("geo_blocked", session=session, geo_result=result, note="geo_outside", bogus="x")
        self.assertEqual(event.partner_id, self.gj_user.partner_id)
        self.assertEqual(event.geo_region, "Maharashtra")
        self.assertEqual(event.distance_km, result["distance_km"])
        self.assertIn("google.com/maps", event.geo_map_url)
        event = self.Event._log("screenshot")
        self.assertFalse(event.partner_id)
        self.assertFalse(event.geo_map_url)

    def test_cleanup(self):
        old_session, _t = self._issue()
        live_session, _t = self._issue(self.mh_user, geo=None)
        old_event = self.Event._log("login", session=live_session)
        new_event = self.Event._log("login", session=live_session)
        old_session._revoke("test")
        self.env.flush_all()
        long_ago = fields.Datetime.now() - timedelta(days=200)
        self.env.cr.execute("UPDATE cc_textile_mobile_session SET write_date = %s WHERE id = %s", (long_ago, old_session.id))
        self.env.cr.execute("UPDATE cc_textile_mobile_event SET create_date = %s WHERE id = %s", (long_ago, old_event.id))
        self.env.invalidate_all()
        self.Session._gc_sessions()
        self.Event._gc_events()
        self.assertFalse(old_session.exists())
        self.assertTrue(live_session.exists())
        self.assertFalse(old_event.exists())
        self.assertTrue(new_event.exists())

    # ── home sections ─────────────────────────────────────────────────────────
    def test_sections_for_customer_type(self):
        Section = self.env["cc.textile.mobile.section"]
        Section.search([]).active = False
        website = self.env["website"].get_current_website()
        other_website = self.env["website"].create({"name": "ZQ Other"})
        wholesaler = self.env.ref("cc_textile_customer_approval.customer_type_wholesaler")
        retailer = self.env.ref("cc_textile_customer_approval.customer_type_retailer")
        everyone = Section.create({"name": "Everyone"})
        for_wholesale = Section.create({"name": "Wholesale", "customer_type_ids": [(6, 0, wholesaler.ids)]})
        Section.create({"name": "Retail", "customer_type_ids": [(6, 0, retailer.ids)]})
        # widgets belong to the app of a website, not to the website field
        Section.create({"name": "Elsewhere", "app_id": self.env["cc.textile.mobile.app"]._get_app(other_website).id})
        here = Section.create({"name": "Here", "app_id": self.env["cc.textile.mobile.app"]._get_app(website).id})

        self.gj_user.partner_id.cc_textile_customer_type_id = wholesaler
        with patch.object(type(website), "_cc_textile_get_current_customer_type", lambda self: wholesaler):
            self.assertEqual(Section._for_current_customer(website), everyone | for_wholesale | here)
        with patch.object(type(website), "_cc_textile_get_current_customer_type", lambda self: self.env["cc.textile.customer.type"]):
            self.assertEqual(Section._for_current_customer(website), everyone | here)

    def test_link_payloads(self):
        Section = self.env["cc.textile.mobile.section"]
        category = self.env["product.public.category"].create({"name": "ZQ Link"})
        cases = [
            ({"link_type": "none"}, {"type": "none"}),
            ({"link_type": "all"}, {"type": "all"}),
            ({"link_type": "category", "link_category_id": category.id},
             {"type": "category", "category_id": category.id, "title": "ZQ Link"}),
            ({"link_type": "category"}, {"type": "none"}),
            ({"link_type": "search", "link_query": "silk"}, {"type": "search", "query": "silk"}),
            ({"link_type": "price", "link_max_price": 499}, {"type": "price", "min_price": 0, "max_price": 499}),
        ]
        for vals, expected in cases:
            self.assertEqual(Section.new({"name": "x", **vals})._link_payload(), expected, vals)
