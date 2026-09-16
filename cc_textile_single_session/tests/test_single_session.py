import base64
import re
import time

from odoo.addons.auth_totp.models.totp import TIMESTEP, hotp
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import HOST


@tagged("post_install", "-at_install", "cc_textile_single_session")
class TestSingleSession(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.internal_user = new_test_user(
            cls.env, login="cc_single_internal", password="cc_single_internal_pw",
            groups="base.group_user",
        )
        cls.portal_user = new_test_user(
            cls.env, login="cc_single_portal", password="cc_single_portal_pw",
            groups="base.group_portal",
        )

    def _use_session(self, session_id):
        self.opener.cookies.clear()
        if session_id:
            self.opener.cookies.set("session_id", session_id, domain=HOST, path="/")

    def _post_form(self, url, values):
        page = self.url_open(url)
        csrf_token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
        return self.url_open(url, data={**values, "csrf_token": csrf_token})

    def _login(self, login, password):
        """Log in through the real /web/login form as a new device.

        A "device" is its session_id cookie; the test opener is shared, so the
        cookie jar is reset before logging in and swapped in by `_is_logged_in`.
        """
        self._use_session(None)
        response = self._post_form("/web/login", {"login": login, "password": password})
        self.assertEqual(response.status_code, 200)
        session_id = self.opener.cookies.get("session_id")
        self.assertTrue(self._is_logged_in(session_id), "login should succeed")
        return session_id

    def _is_logged_in(self, session_id):
        self._use_session(session_id)
        response = self.url_open(
            "/cc_textile/single_session/check",
            json={"jsonrpc": "2.0", "method": "call", "params": {}},
        )
        return response.json()["result"]

    def test_new_login_logs_out_other_device(self):
        for user, password in [
            (self.internal_user, "cc_single_internal_pw"),
            (self.portal_user, "cc_single_portal_pw"),
        ]:
            with self.subTest(login=user.login):
                first_device = self._login(user.login, password)
                second_device = self._login(user.login, password)
                self.assertFalse(self._is_logged_in(first_device))
                self.assertTrue(self._is_logged_in(second_device))
                # The ended session is also revoked in the user's Devices list.
                self.assertEqual(
                    len(self.env["res.device"].sudo().search([
                        ("user_id", "=", user.id), ("revoked", "=", False),
                    ])),
                    1,
                )

    def test_two_factor_login_ends_other_sessions_only_once_completed(self):
        secret = "IRXWM5LT"
        self.internal_user.sudo().totp_secret = secret
        key = base64.b32decode(secret)
        counter = int(time.time() / TIMESTEP)

        def login_with_totp(code_counter):
            self._use_session(None)
            self._post_form("/web/login", {
                "login": "cc_single_internal", "password": "cc_single_internal_pw",
            })
            waiting_session_id = self.opener.cookies.get("session_id")
            # Password accepted, second factor pending: other devices stay logged in.
            self.assertFalse(self._is_logged_in(waiting_session_id))
            self.assertTrue(first_device is None or self._is_logged_in(first_device))
            self._use_session(waiting_session_id)
            # Each code can only be used once, so every login takes the next one.
            self._post_form("/web/login/totp", {"totp_token": str(hotp(key, code_counter))})
            session_id = self.opener.cookies.get("session_id")
            self.assertTrue(self._is_logged_in(session_id))
            return session_id

        first_device = None
        first_device = login_with_totp(counter)
        second_device = login_with_totp(counter + 1)
        self.assertFalse(self._is_logged_in(first_device))
        self.assertTrue(self._is_logged_in(second_device))

    def test_other_users_are_not_affected(self):
        internal_device = self._login("cc_single_internal", "cc_single_internal_pw")
        self._login("cc_single_portal", "cc_single_portal_pw")
        self.assertTrue(self._is_logged_in(internal_device))

    def test_api_login_does_not_log_out_browser(self):
        browser_device = self._login("cc_single_internal", "cc_single_internal_pw")
        uid = self.xmlrpc_common.authenticate(
            self.env.cr.dbname, "cc_single_internal", "cc_single_internal_pw", {},
        )
        self.assertEqual(uid, self.internal_user.id)
        self.assertTrue(self._is_logged_in(browser_device))

    def test_anonymous_check(self):
        self.assertFalse(self._is_logged_in(None))
