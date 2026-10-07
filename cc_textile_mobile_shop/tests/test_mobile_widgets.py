from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .common import MH_PHONE, MUMBAI, MobileShopCase, picture


@tagged("post_install", "-at_install")
class TestMobileShopWidgets(MobileShopCase):
    """Brand, announcements, every home widget and the picture fallbacks."""

    def setUp(self):
        super().setUp()
        self.app = self.env["cc.textile.mobile.app"]._get_app(self.website)
        self.app.section_ids.active = False
        self.Section = self.env["cc.textile.mobile.section"]
        self.token = self._login()

    def _home(self, token=None):
        return {block["title"]: block for block in self._call("home", token=token or self.token)["sections"]}

    def test_brand_and_announcements(self):
        company = self.website.company_id
        company.logo = picture()
        self.app.write({"app_name": False, "accent_color": "#9F1239", "card_style": "square"})
        self.env["cc.textile.mobile.announcement"].create({"message": "ZQ Diwali sale", "app_id": self.app.id})
        status = self._call("session/status", token=self.token)
        brand = status["brand"]
        self.assertEqual(brand["name"], company.name)
        self.assertEqual(brand["accent"], "#9F1239")
        self.assertEqual(brand["card_style"], "square")
        self.assertIn(f"image/res.company/{company.id}/", brand["logo"])
        self.assertIn("ZQ Diwali sale", status["announcements"])
        self.assertEqual(status["shop"]["brand_color"], "#9F1239")
        self.assertEqual(self._image(brand["logo"].replace("/fabtoryx/shop/v1/", "").split("?")[0], self.token).status_code, 200)
        self.app.write({"logo": picture("#000000"), "app_name": "ZQ App"})
        brand = self._call("session/status", token=self.token)["brand"]
        self.assertEqual(brand["name"], "ZQ App")
        self.assertIn("image/cc.textile.mobile.app/", brand["logo"])
        self.assertEqual(self._image(brand["logo"].replace("/fabtoryx/shop/v1/", "").split("?")[0], self.token).status_code, 200)

    def test_other_company_logo_refused(self):
        other = self.env["res.company"].create({"name": "ZQ Other Co", "logo": picture()})
        self.assertEqual(self._image(f"image/res.company/{other.id}/256", self.token).status_code, 404)

    def test_hero_picture_fallback_chain(self):
        hero = self.Section.create({"name": "ZQ Hero", "section_type": "hero", "link_type": "category",
                                    "link_category_id": self.category.id})
        block = self._home()["ZQ Hero"]
        self.assertTrue(block["image_fallback"])
        self.assertIn("image/product.template/", block["image"])
        hero.image_product_id = self.dupatta
        block = self._home()["ZQ Hero"]
        self.assertFalse(block["image_fallback"])
        self.assertIn(f"image/product.template/{self.dupatta.id}/", block["image"])
        hero.image = picture()
        block = self._home()["ZQ Hero"]
        self.assertIn(f"image/cc.textile.mobile.section/{hero.id}/", block["image"])
        self.assertEqual(self._image(block["image"].replace("/fabtoryx/shop/v1/", "").split("?")[0], self.token).status_code, 200)

    def test_promo_without_any_picture_becomes_text_card(self):
        self.Section.create({"name": "ZQ Promo", "section_type": "promo_banner", "link_type": "search", "link_query": "nothing"})
        block = self._home()["ZQ Promo"]
        self.assertFalse(block["image"])
        self.assertTrue(block["image_fallback"])

    def test_category_image_falls_back_to_product(self):
        self.Section.create({"name": "ZQ Cats", "section_type": "category_grid"})
        items = {item["title"]: item for item in self._home()["ZQ Cats"]["items"]}
        tile = items[self.category.name]
        self.assertTrue(tile["image_fallback"])
        self.assertIn("image/product.template/", tile["image"])
        self.category.image_1920 = picture()
        tile = {item["title"]: item for item in self._home()["ZQ Cats"]["items"]}[self.category.name]
        self.assertFalse(tile["image_fallback"])
        self.assertIn("image/product.public.category/", tile["image"])

    def test_countdown_hides_after_end(self):
        countdown = self.Section.create({"name": "ZQ Ends", "section_type": "countdown",
                                         "ends_at": fields.Datetime.now() + timedelta(hours=5)})
        block = self._home()["ZQ Ends"]
        self.assertTrue(block["ends_at"].endswith("Z"))
        countdown.ends_at = fields.Datetime.now() - timedelta(minutes=1)
        self.assertNotIn("ZQ Ends", self._home())

    def test_product_tabs_and_bundles(self):
        tabs = self.Section.create({"name": "ZQ Tabs", "section_type": "product_tabs", "item_ids": [
            (0, 0, {"name": "New", "product_source": "newest"}),
            (0, 0, {"name": "Bundles", "product_source": "bundles"}),
            (0, 0, {"name": "Here", "product_source": "category", "link_type": "category", "link_category_id": self.category.id}),
        ]})
        self.Section.create({"name": "ZQ Bundles", "section_type": "bundle_spotlight"})
        home = self._home()
        block = home["ZQ Tabs"]
        self.assertEqual([tab["title"] for tab in block["tabs"]], ["New", "Bundles", "Here"])
        bundle_tab = block["tabs"][1]
        self.assertTrue(all(card["kind"] == "bundle" for card in bundle_tab["products"]))
        self.assertEqual(bundle_tab["link"]["type"], "bundles")
        self.assertNotIn(self.retail_only.id, [c["id"] for c in block["tabs"][2]["products"]])
        spotlight = home["ZQ Bundles"]
        self.assertIn(self.bundle.id, [c["id"] for c in spotlight["products"]])
        self.assertEqual(spotlight["link"]["type"], "bundles")
        self.assertTrue(tabs.exists())

    def test_bundles_link_lists_bundles(self):
        data = self._call("products", {"kind": "bundle", "category_id": self.category.id}, self.token)
        self.assertEqual([c["id"] for c in data["items"]], [self.bundle.id])

    def test_featured_manual_and_hidden_products(self):
        self.Section.create({"name": "ZQ Featured", "section_type": "featured_product", "product_id": self.kurti.id})
        self.Section.create({"name": "ZQ Hidden Featured", "section_type": "featured_product", "product_id": self.retail_only.id})
        self.Section.create({"name": "ZQ Manual", "section_type": "product_rail", "product_source": "manual",
                             "product_ids": [(6, 0, [self.dupatta.id, self.retail_only.id, self.kurti.id])]})
        home = self._home()
        self.assertEqual(home["ZQ Featured"]["product"]["id"], self.kurti.id)
        self.assertNotIn("ZQ Hidden Featured", home)
        self.assertCountEqual([c["id"] for c in home["ZQ Manual"]["products"]], [self.dupatta.id, self.kurti.id])
        mh_home = self._home(self._login(MH_PHONE, geo=MUMBAI))
        self.assertIn("ZQ Hidden Featured", mh_home)

    def test_items_widgets(self):
        self.Section.create({"name": "ZQ Promises", "section_type": "promises", "item_ids": [
            (0, 0, {"name": "Pan-India", "icon": "truck"}), (0, 0, {"name": "Best price", "icon": "rupee"})]})
        self.Section.create({"name": "ZQ Quotes", "section_type": "testimonials", "item_ids": [
            (0, 0, {"name": "Asha", "subtitle": "Pune", "body": "Lovely", "rating": 4})]})
        self.Section.create({"name": "ZQ Tiles", "section_type": "image_tiles", "tile_layout": "one_two", "item_ids": [
            (0, 0, {"name": "Kurtis", "link_type": "category", "link_category_id": self.category.id}),
            (0, 0, {"name": "Bundles", "link_type": "bundles"}),
            (0, 0, {"name": "Under 300", "link_type": "price", "link_max_price": 300})]})
        self.Section.create({"name": "ZQ Stories", "section_type": "story_circles"})
        self.Section.create({"name": "ZQ Text", "section_type": "text_banner", "subtitle": "Free transport", "link_type": "all"})
        self.Section.create({"name": "ZQ Recent", "section_type": "recently_viewed"})
        home = self._home()
        self.assertEqual([i["icon"] for i in home["ZQ Promises"]["items"]], ["truck", "rupee"])
        quote = home["ZQ Quotes"]["items"][0]
        self.assertEqual((quote["title"], quote["body"], quote["rating"]), ("Asha", "Lovely", 4))
        tiles = home["ZQ Tiles"]
        self.assertEqual(tiles["layout"], "one_two")
        self.assertTrue(all(tile["image"] for tile in tiles["items"]))  # product photos stand in
        self.assertEqual(tiles["items"][1]["link"]["type"], "bundles")
        self.assertIn(f"image/product.template/{self.dupatta.id}/", tiles["items"][2]["image"])  # only product under 300
        self.assertIn(self.category.name, [i["title"] for i in home["ZQ Stories"]["items"]])
        self.assertEqual(home["ZQ Text"]["link"], {"type": "all"})
        self.assertIn("ZQ Recent", home)

    def test_whatsapp_card_uses_app_number_first(self):
        self.Section.create({"name": "ZQ Help", "section_type": "whatsapp_cta"})
        self.app.support_whatsapp = "+919800011122"
        self.assertEqual(self._home()["ZQ Help"]["phone"], "+919800011122")

    def test_customer_type_targeting(self):
        self.Section.create({"name": "ZQ Retail Only", "section_type": "text_banner",
                             "customer_type_ids": [(6, 0, self.type_retailer.ids)]})
        self.assertNotIn("ZQ Retail Only", self._home())
        self.assertIn("ZQ Retail Only", self._home(self._login(MH_PHONE, geo=MUMBAI)))
