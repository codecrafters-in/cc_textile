import base64
import io
import json
from unittest.mock import patch

from PIL import Image

from odoo.tests import TransactionCase, tagged

SEND_PATH = "odoo.addons.cc_textile_whatsapp.tools.interakt_api.InteraktApi.send_raw"


def _png_b64():
    output = io.BytesIO()
    Image.new("RGB", (400, 400), (200, 30, 30)).save(output, format="PNG")
    return base64.b64encode(output.getvalue())


@tagged("post_install", "-at_install", "cc_textile_whatsapp_design_share")
class TestDesignShare(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["cc.wp.account"].create({"name": "Test Interakt", "api_key": "test-key"})
        cls.png = _png_b64()
        template = cls.env["product.template"].create({
            "name": "Design 4521 Kurti", "list_price": 1500.0, "image_1920": cls.png,
        })
        cls.bundle = cls.env["cc.textile.bundle"].create({
            "name": "Design 4521 Set", "product_tmpl_id": template.id,
        })
        plain = cls.env["product.template"].create({"name": "No Image Set", "list_price": 900.0})
        cls.bundle_no_image = cls.env["cc.textile.bundle"].create({
            "name": "No Image Set", "product_tmpl_id": plain.id,
        })
        cls.p1 = cls.env["res.partner"].create({"name": "Asha", "phone": "+91 98765 43210"})
        cls.p2 = cls.env["res.partner"].create({"name": "Binal", "phone": "+91 98765 43211"})
        cls.p_none = cls.env["res.partner"].create({"name": "No Number"})

    def _wizard(self, bundles, partners):
        return self.env["cc.textile.design.share.wizard"].create({
            "bundle_ids": [(6, 0, bundles.ids)],
            "partner_ids": [(6, 0, partners.ids)],
        })

    def test_watermark_helper_returns_distinct_jpeg(self):
        Wizard = self.env["cc.textile.design.share.wizard"]
        data = Wizard._watermarked_jpeg(self.png, self.p1, "Design 4521")
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.format, "JPEG")
        self.assertNotEqual(data, base64.b64decode(self.png))
        other = Wizard._watermarked_jpeg(self.png, self.p2, "Design 4521")
        self.assertNotEqual(data, other)

    def test_send_one_message_per_bundle_and_customer(self):
        wizard = self._wizard(self.bundle | self.bundle_no_image, self.p1 | self.p2 | self.p_none)
        with patch(SEND_PATH, return_value="wamid-1") as send:
            result = wizard.action_send()
        self.assertEqual(send.call_count, 2)
        messages = self.env["cc.wp.message"].search([("model", "=", "res.partner"), ("res_id", "in", (self.p1 | self.p2).ids)])
        self.assertEqual(len(messages), 2)
        self.assertEqual(len(messages.attachment_id), 2)
        for message in messages:
            template = json.loads(message.payload_json)["template"]
            self.assertEqual(template["name"], "design_share")
            self.assertNotIn("fileName", template)
            self.assertIn("/cc_whatsapp/media/", template["headerValues"][0])
            self.assertEqual(template["bodyValues"][0], self.bundle.design_no or self.bundle.name)
            self.assertIn("1,500", template["bodyValues"][2])
        self.assertIn("Sent 2", result["params"]["message"])
        self.assertIn("failed 0", result["params"]["message"])

    def test_cap(self):
        from odoo.exceptions import UserError
        wizard = self._wizard(self.bundle, self.p1)
        with patch("odoo.addons.cc_textile_whatsapp_design_share.wizard.design_share_wizard.MAX_MESSAGES", 1):
            wizard.partner_ids = self.p1 | self.p2
            with self.assertRaises(UserError):
                wizard.action_send()

    def test_salesman_without_whatsapp_group(self):
        user = self.env["res.users"].create({
            "name": "Sales Only", "login": "sales_only_design_share",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("sales_team.group_sale_salesman").id,
            ])],
        })
        Wizard = self.env["cc.textile.design.share.wizard"].with_user(user)
        wizard = Wizard.with_context(
            active_model="cc.textile.bundle", active_ids=self.bundle.ids,
        ).create({"partner_ids": [(6, 0, self.p1.ids)]})
        self.assertTrue(wizard.report_id)
        self.assertIn(str(self.bundle.design_no or self.bundle.name), wizard.preview)
        with patch(SEND_PATH, return_value="wamid-1"):
            result = wizard.action_send()
        self.assertIn("Sent 1", result["params"]["message"])


@tagged("post_install", "-at_install", "cc_textile_whatsapp_design_share")
class TestDesignShareModes(TransactionCase):
    """Individual sending (max 5) vs one carousel message (2-10 cards)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["cc.wp.account"].create({"name": "Test Interakt", "api_key": "test-key"})
        png = _png_b64()
        bundles = cls.env["cc.textile.bundle"]
        for index in range(7):
            template = cls.env["product.template"].create({
                "name": "Design 88%s" % index, "list_price": 1200.0, "image_1920": png,
            })
            bundles |= cls.env["cc.textile.bundle"].create({
                "name": "Design 88%s" % index, "product_tmpl_id": template.id,
            })
        cls.bundles = bundles
        cls.p1 = cls.env["res.partner"].create({"name": "Chetna", "phone": "+91 98765 43212"})
        Reports = cls.env["cc.wp.reports"].with_context(active_test=False)
        Reports.search([("carousel_cards", ">", 0)]).active = False
        cls.carousel_3 = cls.env.ref(
            "cc_textile_whatsapp_design_share.report_design_share_carousel_3"
        )
        cls.carousel_3.active = True

    def _wizard(self, count, mode):
        return self.env["cc.textile.design.share.wizard"].create({
            "bundle_ids": [(6, 0, self.bundles[:count].ids)],
            "partner_ids": [(6, 0, self.p1.ids)],
            "send_mode": mode,
        })

    def test_single_mode_blocks_more_than_five(self):
        from odoo.exceptions import UserError
        wizard = self._wizard(6, "single")
        self.assertIn("allows 5", wizard.warning)
        self.assertIn("carousel", wizard.warning)
        with patch(SEND_PATH) as send, self.assertRaises(UserError):
            wizard.action_send()
        send.assert_not_called()
        self.assertFalse(self._wizard(5, "single").warning)

    def test_carousel_needs_matching_template(self):
        from odoo.exceptions import UserError
        wizard = self._wizard(4, "carousel")
        self.assertFalse(wizard.carousel_report_id)
        self.assertIn("exactly that many cards", wizard.warning)
        self.assertIn("3", wizard.warning)
        with self.assertRaises(UserError):
            wizard.action_send()
        self.assertIn("2 to 10", self._wizard(1, "carousel").warning)

    def test_carousel_sends_one_message_with_cards(self):
        wizard = self._wizard(3, "carousel")
        self.assertEqual(wizard.carousel_report_id, self.carousel_3)
        self.assertFalse(wizard.warning)
        with patch(SEND_PATH, return_value="wamid-carousel") as send:
            result = wizard.action_send()
        self.assertEqual(send.call_count, 1, "3 designs go out as ONE message")
        message = self.env["cc.wp.message"].search(
            [("model", "=", "res.partner"), ("res_id", "=", self.p1.id)]
        )
        self.assertEqual(len(message), 1)
        template = json.loads(message.payload_json)["template"]
        self.assertEqual(template["name"], "design_share_carousel_3")
        cards = template["carouselCards"]
        self.assertEqual(len(cards), 3)
        self.assertEqual(cards[0]["bodyValues"][0], "880")
        self.assertIn("/cc_whatsapp/media/", cards[0]["headerValues"][0])
        self.assertEqual(len({card["headerValues"][0] for card in cards}), 3)
        self.assertIn("Sent 1", result["params"]["message"])
