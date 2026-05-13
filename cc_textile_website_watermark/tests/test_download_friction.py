from pathlib import Path

from odoo.modules.module import get_manifest, get_module_path
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestWatermarkDownloadFriction(TransactionCase):

    def test_watermark_widget_marks_images_as_protected(self):
        product = self.env["product.template"].create({
            "name": "Watermark Download Friction Product",
            "sale_ok": True,
            "website_published": True,
        })
        html = self.env["ir.qweb.field.cc_textile_watermark_image"].record_to_html(
            product,
            "image_1920",
            {
                "tagName": "span",
                "preview_image": "image_128",
                "class": "custom-product-image",
            },
        )
        html = str(html)

        self.assertIn("custom-product-image", html)
        self.assertIn("cc_textile_watermark_protected", html)
        self.assertIn("/cc_textile/watermark/product.template/", html)

    def test_download_friction_assets_are_registered(self):
        frontend_assets = get_manifest("cc_textile_website_watermark")["assets"]["web.assets_frontend"]

        self.assertIn(
            "cc_textile_website_watermark/static/src/js/download_friction.js",
            frontend_assets,
        )
        self.assertIn(
            "cc_textile_website_watermark/static/src/scss/download_friction.scss",
            frontend_assets,
        )

    def test_frontend_asset_bundle_compiles(self):
        bundle = self.env["ir.qweb"]._get_asset_bundle("web.assets_frontend", js=True, css=True)

        self.assertTrue(any(
            "download_friction.js" in str(getattr(asset, "filename", ""))
            or "download_friction.js" in str(getattr(asset, "url", ""))
            for asset in bundle.javascripts
        ))
        self.assertTrue(any(
            "download_friction.scss" in str(getattr(asset, "filename", ""))
            or "download_friction.scss" in str(getattr(asset, "url", ""))
            for asset in bundle.stylesheets
        ))
        bundle.js()
        bundle.css()

    def test_download_friction_supports_cart_fullscreen_viewer(self):
        source = Path(get_module_path("cc_textile_website_watermark")) / "static/src/js/download_friction.js"
        js = source.read_text()

        self.assertIn("cc_textile_watermark_viewer_link", js)
        self.assertIn("/cc_textile/set_builder/watermark/", js)
        self.assertIn("openViewer", js)
        self.assertIn("target", js)
