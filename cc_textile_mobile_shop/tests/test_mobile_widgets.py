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

    def test_product_carousel(self):
        self.Section.create({"name": "ZQ Spotlight", "section_type": "product_carousel", "product_source": "category",
                             "category_id": self.category.id, "limit": 3})
        block = self._home()["ZQ Spotlight"]
        self.assertEqual(len(block["products"]), 3)
        self.assertNotIn(self.retail_only.id, [c["id"] for c in block["products"]])
        self.assertEqual(block["link"]["category_id"], self.category.id)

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

    # ── design families / variants on cards ───────────────────────────────────
    def _family(self):
        Template = self.env["product.template"]
        common = {"sale_ok": True, "is_published": True, "type": "consu", "list_price": 900,
                  "public_categ_ids": [(6, 0, self.category.ids)], "image_1920": picture("#0F766E"),
                  "cc_textile_visible_customer_type_ids": [(6, 0, self.env["cc.textile.customer.type"].search([]).ids)]}
        xl = Template.create({**common, "name": "ZQ Design 9 — XL"})
        xxl = Template.create({**common, "name": "ZQ Design 9 — XXL"})
        family = self.env["cc.textile.design.family"].create({})
        self.env["cc.textile.design.member"].create([
            {"family_id": family.id, "product_tmpl_id": xl.id, "kind": "size", "value_label": "XL", "sequence": 1},
            {"family_id": family.id, "product_tmpl_id": xxl.id, "kind": "size", "value_label": "XXL", "sequence": 2},
        ])
        return xl, xxl

    def test_family_listing_shows_cover_with_size_chips(self):
        xl, xxl = self._family()
        items = {c["id"]: c for c in self._call("products", {"category_id": self.category.id}, self.token)["items"]}
        self.assertIn(xl.id, items)
        self.assertNotIn(xxl.id, items)  # one card per design, like the website
        sizes = items[xl.id]["options"][0]
        self.assertEqual([(v["label"], v["current"]) for v in sizes["values"]], [("XL", True), ("XXL", False)])
        page = self._call("product", {"product_tmpl_id": xl.id}, self.token)
        self.assertEqual([m["label"] for m in page["family"][0]["members"]], ["XL", "XXL"])
        # the sibling's page still opens from the size row
        self.assertEqual(self._call("product", {"product_tmpl_id": xxl.id}, self.token)["card"]["id"], xxl.id)

    def test_family_hides_siblings_the_customer_cannot_see(self):
        xl, xxl = self._family()
        xxl.cc_textile_visible_customer_type_ids = [(6, 0, self.type_retailer.ids)]
        card = next(c for c in self._call("products", {"category_id": self.category.id}, self.token)["items"] if c["id"] == xl.id)
        self.assertEqual(card["options"], [])  # a one-option row is not shown

    def test_variant_card_shows_colour_swatches(self):
        card = next(c for c in self._call("products", {"category_id": self.category.id}, self.token)["items"] if c["id"] == self.kurti.id)
        colour = next(o for o in card["options"] if o["name"] == "ZQ Colour")
        self.assertEqual([v["swatch"] for v in colour["values"]], ["#B7410E", "#0F766E"])
        sizes = next(o for o in card["options"] if o["name"] == "ZQ Size")
        self.assertEqual([v["label"] for v in sizes["values"]], ["M", "L"])
        simple = next(c for c in self._call("products", {"category_id": self.category.id}, self.token)["items"] if c["id"] == self.dupatta.id)
        self.assertEqual(simple["options"], [])

    # ── lazy home ─────────────────────────────────────────────────────────────
    def test_lazy_home_and_section_endpoint(self):
        made = [
            self.Section.create({"name": f"ZQ Lazy {i}", "section_type": "product_rail", "product_source": "category",
                                 "category_id": self.category.id, "sequence": i})
            for i in range(5)
        ]
        self.Section.create({"name": "ZQ Cheap", "section_type": "text_banner", "sequence": 9})
        blocks = self._call("home", {"eager": 2}, self.token)["sections"]
        by_title = {b["title"]: b for b in blocks}
        self.assertTrue(by_title["ZQ Lazy 0"]["products"])
        self.assertNotIn("lazy", by_title["ZQ Lazy 1"])
        shell = by_title["ZQ Lazy 3"]
        self.assertTrue(shell["lazy"])
        self.assertNotIn("products", shell)
        self.assertNotIn("lazy", by_title["ZQ Cheap"])  # nothing to look up: always sent in full
        filled = self._call("home/section", {"section_id": made[3].id}, self.token)["section"]
        self.assertEqual(filled["title"], "ZQ Lazy 3")
        self.assertTrue(filled["products"])
        # eager 0 (older apps) still gets everything built
        self.assertFalse(any(b.get("lazy") for b in self._call("home", token=self.token)["sections"]))

    def test_section_endpoint_respects_targeting(self):
        retail = self.Section.create({"name": "ZQ Retail Lazy", "section_type": "product_rail", "product_source": "newest",
                                      "customer_type_ids": [(6, 0, self.type_retailer.ids)]})
        self.assertIsNone(self._call("home/section", {"section_id": retail.id}, self.token)["section"])
        self.assertIsNone(self._call("home/section", {"section_id": 999999}, self.token)["section"])

    # ── watermark everywhere ──────────────────────────────────────────────────
    def test_category_and_banner_pictures_are_watermarked(self):
        self.website.cc_textile_watermark_mode = "image"  # baked mode stamps every picture
        self.category.image_1920 = picture("#FBF7F2", (600, 800))
        hero = self.Section.create({"name": "ZQ WM Hero", "section_type": "hero", "image": picture("#FBF7F2", (900, 900))})
        other = self._login(MH_PHONE, geo=MUMBAI)
        for path in (f"image/product.public.category/{self.category.id}/512", f"image/cc.textile.mobile.section/{hero.id}/512"):
            mine, theirs = self._image(path, self.token), self._image(path, other)
            self.assertEqual((mine.status_code, theirs.status_code), (200, 200), path)
            self.assertNotEqual(mine.content, theirs.content, path)  # stamped per customer

    def test_logo_is_not_watermarked(self):
        self.app.logo = picture("#000000")
        token_a, token_b = self.token, self._login(MH_PHONE, geo=MUMBAI)
        path = f"image/cc.textile.mobile.app/{self.app.id}/256"
        self.assertEqual(self._image(path, token_a).content, self._image(path, token_b).content)
