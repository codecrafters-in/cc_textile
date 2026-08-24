import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.addons.cc_textile_whatsapp_login.controllers.main import PASSWORD_LOGIN_PATH
from odoo.exceptions import AccessDenied, UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "cc_textile_whatsapp_login")
class TestWhatsAppLogin(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Otp = cls.env["cc.textile.whatsapp.login.otp"]
        cls.params = cls.env["ir.config_parameter"].sudo()
        cls.params.set_param("cc_textile_whatsapp_login.enabled", "1")
        cls.params.set_param("cc_textile_whatsapp_login.interakt_api_key", "test-key")
        cls.params.set_param("cc_textile_whatsapp_login.auto_create_portal", "1")
        cls.params.set_param("cc_textile_whatsapp_login.resend_cooldown_seconds", "1")
        cls.portal_user = new_test_user(
            cls.env,
            login="cc_textile_whatsapp_portal",
            groups="base.group_portal",
            password="password",
        )
        cls.portal_user.partner_id.write({
            "phone": "+91 98765 43210",
        })

    def _create_sent_otp(self, phone="+919876543210", code="123456", purpose="login", signup_name=False):
        token = "public-token"
        return self.Otp.create({
            "phone_e164": phone,
            "code_hash": self.Otp._hash_value(f"{phone}:{code}"),
            "public_token_hash": self.Otp._hash_value(token),
            "session_key": "session-key",
            "expires_at": fields.Datetime.now() + timedelta(minutes=5),
            "last_sent_at": fields.Datetime.now(),
            "max_attempts": 5,
            "purpose": purpose,
            "signup_name": signup_name,
        })

    def test_verify_existing_portal_user(self):
        otp = self._create_sent_otp()

        verified_otp, user = self.Otp.verify_for_login("public-token", "123456")

        self.assertEqual(verified_otp, otp)
        self.assertEqual(user, self.portal_user)
        self.assertEqual(otp.state, "verified")

    def test_wrong_code_increments_attempts(self):
        otp = self._create_sent_otp()

        try:
            self.Otp.verify_for_login("public-token", "000000")
        except AccessDenied:
            pass
        else:
            self.fail("Expected wrong WhatsApp code to raise AccessDenied")

        self.env.invalidate_all()
        otp = self.Otp.browse(otp.id)
        self.assertEqual(otp.attempts, 1)
        self.assertEqual(otp.state, "sent")

    def test_expired_code_is_rejected(self):
        otp = self._create_sent_otp()
        otp.write({"expires_at": fields.Datetime.now() - timedelta(minutes=1)})

        try:
            self.Otp.verify_for_login("public-token", "123456")
        except AccessDenied:
            pass
        else:
            self.fail("Expected expired WhatsApp code to raise AccessDenied")

        self.env.invalidate_all()
        otp = self.Otp.browse(otp.id)
        self.assertEqual(otp.state, "expired")

    def test_duplicate_phone_is_blocked_by_constraint(self):
        # Two customers can no longer share a WhatsApp number (unique constraint).
        user_2 = new_test_user(
            self.env,
            login="cc_textile_whatsapp_portal_2",
            groups="base.group_portal",
            password="password",
        )
        with self.assertRaises(ValidationError):
            user_2.partner_id.phone = "+91 98765 43210"

    def test_internal_user_phone_is_not_allowed(self):
        # Clear the portal contact first so the number is free for the admin.
        self.portal_user.partner_id.phone = False
        self.env.ref("base.user_admin").partner_id.phone = "+91 98765 43210"
        self._create_sent_otp()

        with self.assertRaises(AccessDenied):
            self.Otp.verify_for_login("public-token", "123456")

    def test_login_internal_number_rejected_without_sending(self):
        self.env.ref("base.user_admin").partner_id.phone = "+91 97777 77777"
        with patch.object(type(self.Otp), "_send_interakt_message", return_value="msg-1") as send:
            with self.assertRaises(UserError):
                self.Otp.create_and_send("+91 97777 77777", purpose="login")
        send.assert_not_called()

    def test_signup_creates_portal_user_with_given_name(self):
        self._create_sent_otp(phone="+919111111111", purpose="signup", signup_name="New Customer")

        _otp, user = self.Otp.verify_for_login("public-token", "123456")

        self.assertEqual(user.login, "whatsapp:+919111111111")
        self.assertEqual(user.partner_id.name, "New Customer")
        self.assertTrue(user.has_group("base.group_portal"))
        self.assertFalse(user._is_internal())

    def test_login_for_existing_contact_without_user_creates_user(self):
        # An admin-created contact (no portal user yet) can still log in.
        partner = self.env["res.partner"].create({
            "name": "Backend Customer",
            "phone": "+91 93333 33333",
        })
        self.assertFalse(partner.user_ids)
        self._create_sent_otp(phone="+919333333333", purpose="login")

        _otp, user = self.Otp.verify_for_login("public-token", "123456")

        self.assertEqual(user.partner_id, partner)
        self.assertTrue(user.has_group("base.group_portal"))

    def test_login_unknown_number_is_rejected_without_sending(self):
        with patch.object(type(self.Otp), "_send_interakt_message", return_value="msg-1") as send:
            with self.assertRaises(UserError):
                self.Otp.create_and_send("+91 95555 55555", purpose="login")
        send.assert_not_called()

    def test_signup_existing_number_is_rejected_without_sending(self):
        # portal_user already owns +91 98765 43210.
        with patch.object(type(self.Otp), "_send_interakt_message", return_value="msg-1") as send:
            with self.assertRaises(UserError):
                self.Otp.create_and_send("+91 98765 43210", purpose="signup", name="Someone")
        send.assert_not_called()

    def test_signup_requires_name(self):
        with patch.object(type(self.Otp), "_send_interakt_message", return_value="msg-1") as send:
            with self.assertRaises(UserError):
                self.Otp.create_and_send("+91 96666 66666", purpose="signup", name="")
        send.assert_not_called()

    def test_create_and_send_signup_uses_interakt_without_storing_plain_code(self):
        with patch.object(type(self.Otp), "_send_interakt_message", return_value="msg-1") as send:
            otp = self.Otp.create_and_send("+91 90000 00000", purpose="signup", name="Brand New")

        send.assert_called_once()
        self.assertEqual(otp.purpose, "signup")
        self.assertEqual(otp.signup_name, "Brand New")
        self.assertTrue(otp.get_public_token())
        self.assertEqual(otp.interakt_message_id, "msg-1")
        self.assertNotIn("000000", otp.code_hash)
        self.assertEqual(otp.state, "sent")

    def test_normalize_phone_adds_default_country_code(self):
        for raw in ("8460300889", "+918460300889", "+91 84603 00889",
                    "918460300889", "08460300889", "0091 8460300889"):
            self.assertEqual(self.Otp.normalize_phone(raw), "+918460300889", raw)
        self.assertFalse(self.Otp.normalize_phone(""))

    def test_login_without_country_code_reaches_existing_user(self):
        # The customer types the 10 digits only; it must resolve to the same
        # account as "+91 98765 43210" instead of "no account is linked".
        with patch.object(type(self.Otp), "_send_interakt_message", return_value="msg-1") as send:
            otp = self.Otp.create_and_send("9876543210", purpose="login")

        send.assert_called_once()
        self.assertEqual(otp.phone_e164, "+919876543210")
        self.assertEqual(otp._resolve_login_user(), self.portal_user)

    def test_mistyped_number_is_rejected_without_sending(self):
        with patch.object(type(self.Otp), "_send_interakt_message", return_value="msg-1") as send:
            with self.assertRaises(UserError):
                self.Otp.create_and_send("98765432320", purpose="login")
        send.assert_not_called()

    def test_login_finds_contact_saved_without_country_code(self):
        partner = self.env["res.partner"].create({
            "name": "Bare Number Customer",
            "phone": "8460300889",
            "country_id": False,
        })

        self.assertIn(partner, self.Otp._find_login_partners("+918460300889"))

    def test_resend_cooldown_blocks_immediate_resend(self):
        self._create_sent_otp(phone="+919222222222")

        with self.assertRaises(UserError):
            self.Otp._check_resend_cooldown("+919222222222")


@tagged("post_install", "-at_install", "cc_textile_whatsapp_login")
class TestWhatsAppLoginHttp(HttpCase):
    def test_login_page_renders_whatsapp_form(self):
        response = self.url_open("/web/login")
        html = response.text

        self.assertIn("WhatsApp Number", html)
        self.assertIn("Send WhatsApp Code", html)

    def test_login_page_never_exposes_password_form(self):
        """The email form must not be reachable or advertised from /web/login."""
        for url in ("/web/login", "/web/login?password_login=1"):
            html = self.url_open(url).text

            self.assertNotIn("Log in with Email", html)
            self.assertNotIn(PASSWORD_LOGIN_PATH, html)
            self.assertNotIn("Enter your password", html)

    def test_hidden_password_login_page_can_switch_back_to_whatsapp(self):
        response = self.url_open(PASSWORD_LOGIN_PATH)
        html = response.text

        self.assertIn("Enter your email", html)
        self.assertIn("Log in with WhatsApp", html)
        self.assertNotIn("Send WhatsApp Code", html)

    def test_hidden_password_login_reports_bad_credentials_in_place(self):
        """A failed POST must stay on the hidden page, not fall back to the OTP form."""
        page = self.url_open(PASSWORD_LOGIN_PATH)
        csrf_token = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)

        response = self.url_open(
            PASSWORD_LOGIN_PATH,
            data={
                "login": "admin",
                "password": "definitely-not-the-password",
                "type": "password",
                "csrf_token": csrf_token,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Wrong login/password", response.text)
        self.assertIn("Enter your email", response.text)
