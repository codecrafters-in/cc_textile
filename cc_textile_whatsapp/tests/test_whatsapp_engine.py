from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from odoo.addons.cc_textile_whatsapp.tools.interakt_api import InteraktApi, InteraktError

SEND_PATH = "odoo.addons.cc_textile_whatsapp.tools.interakt_api.InteraktApi.send_raw"


@tagged("post_install", "-at_install", "cc_textile_whatsapp")
class TestWhatsAppEngine(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.account = cls.env["cc.wp.account"].create({
            "name": "Test Interakt",
            "api_key": "test-key",
        })
        cls.partner = cls.env["res.partner"].create({
            "name": "Asha Patel",
            "phone": "+91 98765 43210",
        })
        cls.otp_report = cls.env.ref("cc_textile_whatsapp.report_otp")
        cls.approved_report = cls.env.ref("cc_textile_whatsapp.report_test_notify")

    # ------------------------------------------------------------------
    # Number helpers
    # ------------------------------------------------------------------
    def test_whatsapp_phone_prefers_phone(self):
        self.assertEqual(self.partner._whatsapp_phone(), "+919876543210")

    def test_split_number(self):
        cc, national = self.env["cc.wp.reports"]._split_number("+919876543210")
        self.assertEqual(cc, "+91")
        self.assertEqual(national, "9876543210")

    def test_split_number_without_country_code(self):
        # Interakt rejects {"countryCode": false, ...}, so a bare local number
        # must still come back with the account's dialling code.
        cc, national = self.env["cc.wp.reports"]._split_number("8460300889")
        self.assertEqual(cc, "+91")
        self.assertEqual(national, "8460300889")

    def test_normalize_number_variants(self):
        Reports = self.env["cc.wp.reports"]
        for raw in ("8460300889", "+918460300889", "+91 84603 00889",
                    "918460300889", "08460300889", "0091 8460300889"):
            self.assertEqual(Reports._normalize_number(raw), "+918460300889", raw)
        self.assertEqual(Reports._normalize_number("+971501234567"), "+971501234567")
        self.assertFalse(Reports._normalize_number(""))
        self.assertFalse(Reports._normalize_number("no digits here"))

    def test_normalize_number_rejects_typos(self):
        Reports = self.env["cc.wp.reports"]
        # Eleven digits is not a local mobile, and must not be re-read as an
        # international number either -- "+98765432320" is a valid *Iranian*
        # number, so guessing would send the code to a stranger.
        self.assertFalse(Reports._normalize_number("98765432320"))
        self.assertFalse(Reports._normalize_number("12345"))

    def test_send_to_number_without_country_code(self):
        with patch(SEND_PATH, return_value="uid-1") as send:
            message = self.otp_report.send_to_number("8460300889", values={"code": "591441", "minutes": 5})
        self.assertEqual(message.state, "sent")
        payload = send.call_args[0][0]
        self.assertEqual(payload["countryCode"], "+91")
        self.assertEqual(payload["phoneNumber"], "8460300889")

    def test_partner_number_saved_without_country_code(self):
        partner = self.env["res.partner"].create({
            "name": "Bare Number",
            "phone": "8460300889",
            "country_id": self.env.ref("base.in").id,
        })
        self.assertEqual(partner._whatsapp_phone(), "+918460300889")

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def test_render_template_payload(self):
        rendered = self.otp_report._render(self.partner, {"code": "654321"})
        payload = rendered["payload"]
        self.assertEqual(payload["type"], "Template")
        self.assertEqual(payload["template"]["name"], "login_otp")
        self.assertEqual(payload["template"]["bodyValues"], ["654321"])
        self.assertEqual(payload["template"]["buttonValues"], {"0": ["654321"]})
        # 'minutes' is preview-only, never a template value.
        self.assertNotIn("minutes", str(payload["template"].get("bodyValues")))

    def test_render_free_text_payload(self):
        report = self.env["cc.wp.reports"].create({
            "name": "Plain",
            "code": "plain_test",
            "model_id": self.env.ref("base.model_res_partner").id,
            "report_type": "free_text",
            "body": "Hi {{name}}, welcome!",
            "variable_ids": [(0, 0, {
                "name": "name", "line_type": "body",
                "field_type": "field", "field_name": "name",
            })],
        })
        rendered = report._render(self.partner)
        self.assertEqual(rendered["payload"]["type"], "Text")
        self.assertEqual(rendered["payload"]["data"]["message"], "Hi Asha Patel, welcome!")

    # ------------------------------------------------------------------
    # Sending
    # ------------------------------------------------------------------
    def test_send_success_sets_state_and_posts_chatter(self):
        with patch(SEND_PATH, return_value="wamid-1") as send:
            messages = self.approved_report.send(self.partner, category="approved")
        send.assert_called_once()
        self.assertEqual(messages.state, "sent")
        self.assertEqual(messages.interakt_msg_uid, "wamid-1")
        self.assertTrue(messages.mail_message_id)
        self.assertEqual(messages.mail_message_id.message_type, "whatsapp_message")
        self.assertIn(messages.mail_message_id, self.partner.message_ids)

    def test_send_error_records_failure(self):
        with patch(SEND_PATH, side_effect=InteraktError("bad template", "template")):
            messages = self.approved_report.send(self.partner)
        self.assertEqual(messages.state, "error")
        self.assertEqual(messages.failure_type, "template")
        self.assertIn("bad template", messages.failure_reason)

    def test_send_to_number_otp_not_posted_in_chatter(self):
        with patch(SEND_PATH, return_value="wamid-otp"):
            message = self.otp_report.send_to_number(
                "+919876543211", values={"code": "111222"}, category="otp"
            )
        self.assertEqual(message.state, "sent")
        self.assertEqual(message.category, "otp")
        # OTP must never leak into a record chatter.
        self.assertFalse(message.mail_message_id)

    def test_invalid_number_yields_error_message(self):
        partner = self.env["res.partner"].create({"name": "No Phone"})
        with patch(SEND_PATH) as send:
            messages = self.approved_report.send(partner)
        send.assert_not_called()
        self.assertEqual(messages.state, "error")
        self.assertEqual(messages.failure_type, "phone_invalid")

    # ------------------------------------------------------------------
    # Chatter availability
    # ------------------------------------------------------------------
    def test_can_use_whatsapp_for_partner(self):
        self.assertTrue(self.env["cc.wp.reports"]._can_use_whatsapp("res.partner"))
        self.assertFalse(self.env["cc.wp.reports"]._can_use_whatsapp("ir.config_parameter"))

    # ------------------------------------------------------------------
    # Webhook
    # ------------------------------------------------------------------
    def test_record_webhook_updates_state(self):
        with patch(SEND_PATH, return_value="wamid-hook"):
            message = self.approved_report.send(self.partner)
        ok = self.env["cc.wp.message"].record_webhook({"id": "wamid-hook", "status": "delivered"})
        self.assertTrue(ok)
        message.invalidate_recordset()
        self.assertEqual(message.state, "delivered")

    def _interakt_hook(self, uid, kind, status, code=None, reason=None):
        return {
            "version": "1.0", "timestamp": "2026-11-22T08:11:13Z",
            "type": "message_api_%s" % kind,
            "data": {
                "customer": {"id": "c1", "channel_phone_number": "917043831200"},
                "message": {
                    "id": uid, "message_status": status,
                    "channel_error_code": code, "channel_failure_reason": reason,
                },
            },
        }

    def test_record_webhook_interakt_nested_failed(self):
        with patch(SEND_PATH, return_value="wamid-fail"):
            message = self.approved_report.send(self.partner)
        ok = self.env["cc.wp.message"].record_webhook(self._interakt_hook(
            "wamid-fail", "failed", "Failed", "131049",
            "Message failed to send to maintain healthy ecosystem engagement",
        ))
        self.assertTrue(ok)
        self.assertEqual(message.state, "error")
        self.assertEqual(message.webhook_status, "failed")
        self.assertIn("131049", message.failure_reason)
        self.assertIn("healthy ecosystem", message.failure_reason)

    def test_record_webhook_interakt_nested_never_downgrades(self):
        with patch(SEND_PATH, return_value="wamid-read"):
            message = self.approved_report.send(self.partner)
        Message = self.env["cc.wp.message"]
        Message.record_webhook(self._interakt_hook("wamid-read", "read", "Read"))
        self.assertEqual(message.state, "read")
        Message.record_webhook(self._interakt_hook("wamid-read", "delivered", "Delivered"))
        self.assertEqual(message.state, "read", "a late delivered must not undo read")
        self.assertFalse(Message.record_webhook(self._interakt_hook("unknown-id", "read", "Read")))

    def test_webhook_signature(self):
        import hashlib
        import hmac
        body = b'{"type": "message_api_read"}'
        self.account.webhook_secret = False
        self.assertTrue(self.account._check_webhook_signature(body, None))
        self.account.webhook_secret = "s3cret"
        good = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
        self.assertTrue(self.account._check_webhook_signature(body, good))
        self.assertFalse(self.account._check_webhook_signature(body, "sha256=00"))
        self.assertFalse(self.account._check_webhook_signature(body, None))

    def test_api_send_raw_failure_type_mapping(self):
        api = InteraktApi(self.account)
        self.assertEqual(api._failure_type_from_status(401), "account")
        self.assertEqual(api._failure_type_from_status(422), "template")
        self.assertEqual(api._failure_type_from_status(429), "whatsapp_recoverable")
