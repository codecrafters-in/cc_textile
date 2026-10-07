from datetime import timedelta

from odoo import fields
from odoo.tests import new_test_user, tagged

from .common import DEV_CODE, GJ_PHONE, MH_PHONE, MUMBAI, SURAT, MobileShopCase


@tagged("post_install", "-at_install")
class TestMobileShopAuth(MobileShopCase):
    """Sign-in, device sessions and the location rule over HTTP."""

    def _events(self, partner, event_type):
        return self.env["cc.textile.mobile.event"].search([
            ("partner_id", "=", partner.id), ("event_type", "=", event_type),
        ])

    # ── sign-in ───────────────────────────────────────────────────────────────
    def test_login_refused_outside_state_and_logged(self):
        self.assertEqual(self._send(GJ_PHONE, MUMBAI)["code"], "geo_outside")
        self.assertEqual(self._send(GJ_PHONE)["code"], "geo_required")
        self.assertEqual(self._send(GJ_PHONE, dict(SURAT, mocked=True))["code"], "geo_mocked")
        blocked = self._events(self.gj_customer, "login_blocked")
        self.assertEqual(len(blocked), 3)
        self.assertEqual(set(blocked.mapped("note")), {"geo_outside", "geo_required", "geo_mocked"})
        outside = blocked.filtered(lambda event: event.note == "geo_outside")
        self.assertAlmostEqual(outside.geo_lat, MUMBAI["lat"], places=3)
        self.assertGreater(outside.distance_km, 100)
        self.assertEqual(outside.phone, "+91" + GJ_PHONE)

    def test_login_refused_when_customer_leaves_state_between_send_and_verify(self):
        sent = self._send(GJ_PHONE, SURAT)
        _, ver = self._post("auth/otp/verify", {"token": sent["token"], "code": DEV_CODE, "geo": MUMBAI})
        self.assertEqual(ver["code"], "geo_outside")
        self.assertFalse(self.env["cc.textile.mobile.session"].search([("partner_id", "=", self.gj_customer.id)]))

    def test_login_success_creates_session_and_logs(self):
        token = self._login()
        self.assertTrue(token.startswith("fbx_"))
        session = self._session(token)
        self.assertEqual(session.partner_id, self.gj_customer)
        self.assertEqual(session.device_name, "Test phone")
        self.assertEqual(session.platform, "android")
        self.assertEqual(session.geo_status, "ok")
        self.assertEqual(session.geo_city, "Surat")
        self.assertNotEqual(session.token_hash, token)
        self.assertEqual(len(self._events(self.gj_customer, "login")), 1)

    def test_wrong_code_refused(self):
        sent = self._send(GJ_PHONE, SURAT)
        _, ver = self._post("auth/otp/verify", {"token": sent["token"], "code": "000000", "geo": SURAT})
        self.assertFalse(ver["ok"])
        self.assertIn("Invalid", ver["error"])

    def test_unfenced_customer_needs_no_location(self):
        token = self._login(MH_PHONE, geo=None)
        status = self._call("session/status", token=token)
        self.assertFalse(status["geo"]["required"])
        self.assertTrue(self._call("products", {"category_id": self.category.id}, token)["total"])

    def test_require_location_for_everyone(self):
        self.env["ir.config_parameter"].sudo().set_param("cc_textile_mobile_shop.require_location_for_all", "True")
        self.assertEqual(self._send(MH_PHONE)["code"], "geo_required")
        token = self._login(MH_PHONE, geo=MUMBAI)
        self.assertTrue(self._call("session/status", token=token)["geo"]["required"])

    def test_unknown_number_must_sign_up(self):
        res = self._send("9700099999", SURAT)
        self.assertFalse(res["ok"])
        self.assertIn("sign up", res["error"])

    def test_blocked_customer_cannot_sign_in_and_is_signed_out(self):
        token = self._login()
        self.gj_customer.action_cc_textile_block()
        status, _ = self._post("session/status", token=token)
        self.assertEqual(status, 401)
        self.assertEqual(self._session(token).revoked_reason, "Customer blocked")
        self.assertFalse(self._send(GJ_PHONE, SURAT)["ok"])

    def test_staff_number_refused(self):
        staff = new_test_user(self.env, login="zq_staff", groups="base.group_user")
        staff.partner_id.phone = "+919000077777"
        res = self._send("9000077777", SURAT)
        self.assertFalse(res["ok"])
        self.assertIn("staff", res["error"])
        # Even where the website allows staff WhatsApp login, the app refuses it.
        self.env["ir.config_parameter"].sudo().set_param("cc_textile_whatsapp_login.allow_internal", "True")
        sent = self._send("9000077777", SURAT)
        self.assertTrue(sent["ok"], sent)
        _, ver = self._post("auth/otp/verify", {"token": sent["token"], "code": DEV_CODE, "geo": SURAT})
        self.assertFalse(ver["ok"])
        self.assertIn("staff", ver["error"])

    # ── sessions ──────────────────────────────────────────────────────────────
    def test_bad_token_and_logout(self):
        self.assertEqual(self._post("session/status", token="fbx_nope")[0], 401)
        self.assertEqual(self._post("session/status")[0], 401)
        token = self._login()
        self._call("session/logout", token=token)
        self.assertEqual(self._post("session/status", token=token)[0], 401)
        self.assertEqual(len(self._events(self.gj_customer, "logout")), 1)

    def test_new_login_revokes_previous_device(self):
        first = self._login()
        second = self._login()
        self.assertEqual(self._post("session/status", token=first)[0], 401)
        self.assertEqual(self._session(first).revoked_reason, "Signed in on another device")
        self.assertEqual(self._post("session/status", token=second)[0], 200)

    def test_several_devices_when_allowed(self):
        self.env["ir.config_parameter"].sudo().set_param("cc_textile_mobile_shop.single_device", "False")
        first = self._login()
        self._login()
        self.assertEqual(self._post("session/status", token=first)[0], 200)

    def test_expired_session(self):
        token = self._login()
        self._session(token).sudo().write({"expires_at": fields.Datetime.now() - timedelta(minutes=1)})
        self.assertEqual(self._post("session/status", token=token)[0], 401)
        self.assertEqual(self._session(token).revoked_reason, "Expired")

    def test_status_payload(self):
        token = self._login()
        data = self._call("session/status", token=token)
        self.assertEqual(data["user"]["partner_id"], self.gj_customer.id)
        self.assertEqual(data["user"]["customer_type"], self.type_wholesaler.name)
        self.assertEqual(data["user"]["state"], "Gujarat")
        self.assertTrue(data["access"]["has_access"])
        self.assertTrue(data["access"]["can_order"])
        self.assertEqual(data["geo"]["fenced_state"], "Gujarat")
        self.assertEqual(data["approval"]["state"], "approved")
        self.assertTrue(data["shop"]["order_now"])
        self.assertEqual(data["shop"]["min_order_amount"], 1500)
        self.assertEqual(data["counts"], {"cart": 0, "wishlist": 0})

    # ── location while signed in ──────────────────────────────────────────────
    def test_leaving_state_blocks_shop_and_logs_once(self):
        token = self._login()
        res = self._call("session/geo", {"geo": MUMBAI}, token)
        self.assertFalse(res["allowed"])
        self.assertEqual(self._refused("products", {}, token), "geo_outside")
        self.assertEqual(self._refused("cart", {}, token), "geo_outside")
        # status / geo / logout stay reachable so the app can show the block and recover
        self._call("session/status", token=token)
        self._call("session/geo", {"geo": MUMBAI}, token)
        self.assertEqual(len(self._events(self.gj_customer, "geo_blocked")), 1)
        self.assertTrue(self._call("session/geo", {"geo": SURAT}, token)["allowed"])
        self._call("products", {}, token)

    def test_mock_location_while_signed_in(self):
        token = self._login()
        res = self._call("session/geo", {"geo": dict(SURAT, mocked=True)}, token)
        self.assertEqual(res["code"], "geo_mocked")
        self.assertEqual(self._refused("products", {}, token), "geo_mocked")

    def test_stale_location_asks_for_a_new_fix(self):
        token = self._login()
        self._session(token).sudo().write({"geo_checked_at": fields.Datetime.now() - timedelta(minutes=16)})
        self.assertEqual(self._refused("products", {}, token), "geo_stale")
        self.assertEqual(self._image(f"image/product.template/{self.kurti.id}/256", token).status_code, 403)
        self._call("session/geo", {"geo": SURAT}, token)
        self._call("products", {}, token)

    def test_stale_window_follows_setting(self):
        self.env["ir.config_parameter"].sudo().set_param("cc_textile_mobile_shop.geo_max_age_minutes", "60")
        token = self._login()
        self._session(token).sudo().write({"geo_checked_at": fields.Datetime.now() - timedelta(minutes=30)})
        self._call("products", {}, token)
        self.assertEqual(self._call("session/status", token=token)["geo"]["max_age_minutes"], 60)

    # ── capture log ───────────────────────────────────────────────────────────
    def test_screenshot_events_logged(self):
        token = self._login()
        self._call("session/event", {"type": "screenshot", "screen": "product/42"}, token)
        self._call("session/event", {"type": "screen_record", "screen": "home"}, token)
        self.assertEqual(self._refused("session/event", {"type": "anything"}, token), "error")
        shot = self._events(self.gj_customer, "screenshot")
        self.assertEqual(shot.screen, "product/42")
        self.assertEqual(shot.session_id, self._session(token))
        self.assertEqual(len(self._events(self.gj_customer, "screen_record")), 1)

    # ── browser access ────────────────────────────────────────────────────────
    def _preflight(self, path, origin="http://localhost:8081"):
        return self.opener.request("OPTIONS", self.base_url() + "/fabtoryx/shop/v1/" + path, headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-odoo-database",
        })

    def test_browser_access_off_by_default(self):
        res = self._preflight("auth/otp/send")
        self.assertNotIn("Access-Control-Allow-Origin", res.headers)
        res = self.url_open("/fabtoryx/shop/v1/session/status", data="{}", headers={
            **self._headers(self._login()), "Origin": "http://localhost:8081",
        })
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("Access-Control-Allow-Origin", res.headers)

    def test_browser_access_for_listed_origin(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "cc_textile_mobile_shop.cors_origins", "http://localhost:8081, https://preview.example.com/",
        )
        for path in ("auth/otp/send", "products", f"image/product.template/{self.kurti.id}/256"):
            res = self._preflight(path)
            self.assertEqual(res.status_code, 204, path)
            self.assertEqual(res.headers["Access-Control-Allow-Origin"], "http://localhost:8081", path)
            self.assertIn("X-Odoo-Database", res.headers["Access-Control-Allow-Headers"])
            self.assertIn("Authorization", res.headers["Access-Control-Allow-Headers"])
        self.assertEqual(self._preflight("products", "https://preview.example.com").headers["Access-Control-Allow-Origin"],
                         "https://preview.example.com")
        self.assertNotIn("Access-Control-Allow-Origin", self._preflight("products", "https://evil.example.com").headers)

        origin = {"Origin": "http://localhost:8081"}
        self._age_codes()
        res = self.url_open("/fabtoryx/shop/v1/auth/otp/send", data='{"phone": "%s"}' % GJ_PHONE,
                            headers={**self._headers(), **origin})
        self.assertEqual(res.headers["Access-Control-Allow-Origin"], "http://localhost:8081")
        token = self._login()
        res = self.url_open("/fabtoryx/shop/v1/products", data="{}", headers={**self._headers(token), **origin})
        self.assertTrue(res.json()["ok"])
        self.assertEqual(res.headers["Access-Control-Allow-Origin"], "http://localhost:8081")
        # pictures carry the header too (they are sent from memory, never as
        # an nginx X-Accel redirect that would drop it) and have real bytes
        res = self.url_open(f"/fabtoryx/shop/v1/image/product.template/{self.kurti.id}/512",
                            headers={**self._headers(token), **origin})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers["Access-Control-Allow-Origin"], "http://localhost:8081")
        self.assertGreater(len(res.content), 100)
        self.assertNotIn("X-Accel-Redirect", res.headers)
        # an expired token must still reach the app as a 401 it can read
        res = self.url_open("/fabtoryx/shop/v1/products", data="{}", headers={**self._headers("fbx_nope"), **origin})
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.headers["Access-Control-Allow-Origin"], "http://localhost:8081")
