from unittest.mock import Mock

from odoo import fields
from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.website_sale.tests.common import MockRequest, WebsiteSaleCommon
from odoo.addons.cc_textile_set_builder_watermark.controllers.main import (
    CCTextileSetBuilderWatermark,
)


@tagged("post_install", "-at_install", "cc_textile_set_builder_watermark")
class TestSetBuilderWatermarkCart(WebsiteSaleCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.portal_user = new_test_user(
            cls.env,
            login="cc_textile_set_watermark_portal",
            groups="base.group_portal",
            password="password",
        )
        cls.option_product = cls.env["product.template"].create({
            "name": "Watermark Option",
            "sale_ok": True,
            "website_published": True,
            "list_price": 25.0,
            "image_1920": cls._create_image("red"),
        })
        cls.combo = cls.env["product.combo"].create({
            "name": "Watermark Combo",
            "combo_item_ids": [
                Command.create({
                    "product_id": cls.option_product.product_variant_id.id,
                    "extra_price": 5.0,
                }),
            ],
        })
        cls.set_product = cls.env["product.template"].create({
            "name": "Watermark Set",
            "sale_ok": True,
            "website_published": True,
            "type": "combo",
            "combo_ids": [Command.link(cls.combo.id)],
        })
        cls.textile_set = cls.env["cc.textile.set"].create({
            "name": "Watermark Set",
            "code": "WATERMARK-SET",
            "product_tmpl_id": cls.set_product.id,
            "combo_id": cls.combo.id,
        })
        cls.set_product.cc_textile_set_id = cls.textile_set
        cls.order = cls.env["sale.order"].create({
            "partner_id": cls.portal_user.partner_id.id,
            "website_id": cls.website.id,
        })
        cls.parent_line = cls.env["sale.order.line"].create({
            "order_id": cls.order.id,
            "product_id": cls.set_product.product_variant_id.id,
            "product_uom_qty": 1.0,
        })
        cls.combo_item = cls.combo.combo_item_ids[:1]
        cls.child_line = cls.env["sale.order.line"].create({
            "order_id": cls.order.id,
            "product_id": cls.option_product.product_variant_id.id,
            "product_uom_qty": 1.0,
            "linked_line_id": cls.parent_line.id,
            "combo_item_id": cls.combo_item.id,
        })
        cls.previous_order = cls.env["sale.order"].create({
            "partner_id": cls.portal_user.partner_id.id,
            "website_id": cls.website.id,
            "state": "sale",
        })
        cls.previous_parent_line = cls.env["sale.order.line"].create({
            "order_id": cls.previous_order.id,
            "product_id": cls.set_product.product_variant_id.id,
            "product_uom_qty": 1.0,
        })
        cls.previous_child_line = cls.env["sale.order.line"].create({
            "order_id": cls.previous_order.id,
            "product_id": cls.option_product.product_variant_id.id,
            "product_uom_qty": 1.0,
            "linked_line_id": cls.previous_parent_line.id,
            "combo_item_id": cls.combo_item.id,
        })

    def test_cart_lines_render_watermarked_combo_item_media(self):
        with MockRequest(
            self.env(user=self.portal_user),
            website=self.website,
            sale_order_id=self.order.id,
        ) as request:
            request.session.uid = self.portal_user.id
            html = self.env["ir.ui.view"]._render_template(
                "website_sale.cart_lines",
                {
                    "website_sale_order": self.order,
                    "date": fields.Date.today(),
                    "suggested_products": self.env["product.product"],
                },
            )

        html = str(html)
        self.assertIn("cc_textile_set_combo_item_media", html)
        self.assertIn(
            f"/cc_textile/set_builder/watermark/cart_combo/{self.child_line.id}/image_128",
            html,
        )
        self.assertIn(
            f"/cc_textile/set_builder/watermark/cart_combo/{self.child_line.id}/image_1920",
            html,
        )
        self.assertIn("cc_textile_watermark_viewer_link", html)
        self.assertNotIn('target="_blank"', html)
        self.assertNotIn("cart_textile_set_combo_item_media' not found", html)

    def test_quick_reorder_uses_product_watermark_for_previous_combo_item_media(self):
        with MockRequest(
            self.env(user=self.portal_user),
            website=self.website,
            sale_order_id=self.order.id,
        ) as request:
            request.session.uid = self.portal_user.id
            html = self.env["ir.ui.view"]._render_template(
                "website_sale.quick_reorder_history",
                {
                    "website_sale_order": self.order,
                    "order_history": [{
                        "label": "Today",
                        "lines": self.previous_parent_line,
                    }],
                },
            )

        html = str(html)
        self.assertIn("cc_textile_set_combo_item_media", html)
        self.assertIn(
            f"/cc_textile/watermark/product.product/{self.previous_child_line.product_id.id}/image_128",
            html,
        )
        self.assertIn(
            f"/cc_textile/watermark/product.product/{self.previous_child_line.product_id.id}/image_1920",
            html,
        )
        self.assertNotIn(
            f"/cc_textile/set_builder/watermark/cart_combo/{self.previous_child_line.id}",
            html,
        )
        self.assertIn("cc_textile_watermark_viewer_link", html)

    def test_cart_combo_watermark_route_returns_private_image(self):
        controller = CCTextileSetBuilderWatermark()

        with MockRequest(
            self.env(user=self.portal_user),
            website=self.website,
            sale_order_id=self.order.id,
        ) as request:
            request.session.uid = self.portal_user.id
            request.make_response = Mock(return_value="response")
            response = CCTextileSetBuilderWatermark.cart_combo_item_image.__wrapped__(
                controller,
                self.child_line.id,
                "image_128",
            )

        self.assertEqual(response, "response")
        payload = request.make_response.call_args.args[0]
        headers = request.make_response.call_args.kwargs["headers"]
        self.assertTrue(payload)
        self.assertIn(("Content-Type", "image/jpeg"), headers)
        self.assertIn(("Cache-Control", "private, max-age=300"), headers)
