from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessDenied, UserError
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

    def _create_sent_otp(self, phone="+919876543210", code="123456"):
        token = "public-token"
        return self.Otp.create({
            "phone_e164": phone,
            "code_hash": self.Otp._hash_value(f"{phone}:{code}"),
            "public_token_hash": self.Otp._hash_value(token),
            "session_key": "session-key",
            "expires_at": fields.Datetime.now() + timedelta(minutes=5),
            "last_sent_at": fields.Datetime.now(),
            "max_attempts": 5,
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

    def test_duplicate_phone_is_rejected(self):
        user_2 = new_test_user(
            self.env,
            login="cc_textile_whatsapp_portal_2",
            groups="base.group_portal",
            password="password",
        )
        user_2.partner_id.phone = "+91 98765 43210"
        self._create_sent_otp()

        with self.assertRaises(AccessDenied):
            self.Otp.verify_for_login("public-token", "123456")

    def test_internal_user_phone_is_not_allowed(self):
        self.env.ref("base.user_admin").partner_id.phone = "+91 98765 43210"
        self.portal_user.partner_id.phone = False
        self._create_sent_otp()

        with self.assertRaises(AccessDenied):
            self.Otp.verify_for_login("public-token", "123456")

    def test_auto_creates_portal_user_for_new_phone(self):
        self._create_sent_otp(phone="+919111111111")

        _otp, user = self.Otp.verify_for_login("public-token", "123456")

        self.assertEqual(user.login, "whatsapp:+919111111111")
        self.assertTrue(user.has_group("base.group_portal"))
        self.assertFalse(user._is_internal())

    def test_create_and_send_uses_interakt_without_storing_plain_code(self):
        with patch.object(type(self.Otp), "_send_interakt_message", return_value="msg-1") as send:
            otp = self.Otp.create_and_send("+91 90000 00000")

        send.assert_called_once()
        self.assertTrue(otp.get_public_token())
        self.assertEqual(otp.interakt_message_id, "msg-1")
        self.assertNotIn("000000", otp.code_hash)
        self.assertEqual(otp.state, "sent")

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
        self.assertIn("Log in with Email", html)

    def test_password_login_page_can_switch_back_to_whatsapp(self):
        response = self.url_open("/web/login?password_login=1")
        html = response.text

        self.assertIn("Enter your email", html)
        self.assertIn("Log in with WhatsApp", html)
