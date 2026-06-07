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

    def test_api_send_raw_failure_type_mapping(self):
        api = InteraktApi(self.account)
        self.assertEqual(api._failure_type_from_status(401), "account")
        self.assertEqual(api._failure_type_from_status(422), "template")
        self.assertEqual(api._failure_type_from_status(429), "whatsapp_recoverable")
