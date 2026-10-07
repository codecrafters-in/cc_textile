from odoo.tests import tagged

from .common import MH_PHONE, MUMBAI, MobileShopCase, picture


@tagged("post_install", "-at_install")
class TestMobileShopCatalog(MobileShopCase):
    """Home screen, listing filters / sorting, product pages, wishlist and
    the watermarked image route, as the Gujarat wholesaler (15% off) sees
    them unless a test says otherwise."""

    def setUp(self):
        super().setUp()
        self.token = self._login()

    def _list(self, **body):
        return self._call("products", {"category_id": self.category.id, **body}, self.token)

    # ── listing ───────────────────────────────────────────────────────────────
    def test_listing_respects_customer_type_visibility(self):
        ids = self._ids(self._list()["items"])
        self.assertCountEqual(ids, [self.kurti.id, self.dupatta.id, self.sold_out.id, self.bundle.id])
        mh_token = self._login(MH_PHONE, geo=MUMBAI)
        ids = self._ids(self._call("products", {"category_id": self.category.id}, mh_token)["items"])
        self.assertIn(self.retail_only.id, ids)

    def test_customer_type_pricing(self):
        cards = {card["id"]: card for card in self._list()["items"]}
        self.assertAlmostEqual(cards[self.kurti.id]["price"], 850)
        self.assertAlmostEqual(cards[self.dupatta.id]["price"], 170)
        mh_token = self._login(MH_PHONE, geo=MUMBAI)
        cards = {card["id"]: card for card in self._call("products", {"category_id": self.category.id}, mh_token)["items"]}
        self.assertAlmostEqual(cards[self.kurti.id]["price"], 1000)

    def test_card_kinds_and_bundle_per_piece(self):
        cards = {card["id"]: card for card in self._list()["items"]}
        self.assertEqual(cards[self.kurti.id]["kind"], "variant")
        self.assertEqual(cards[self.dupatta.id]["kind"], "simple")
        bundle = cards[self.bundle.id]
        self.assertEqual(bundle["kind"], "bundle")
        self.assertEqual(bundle["pieces"], self.bundle_pieces)
        self.assertAlmostEqual(bundle["per_piece"], bundle["price"] / self.bundle_pieces)
        self.assertFalse(cards[self.sold_out.id]["in_stock"])
        self.assertTrue(cards[self.dupatta.id]["in_stock"])
        self.assertTrue(cards[self.kurti.id]["image"].startswith(f"/fabtoryx/shop/v1/image/product.template/{self.kurti.id}/"))

    def test_filters(self):
        self.assertEqual(self._ids(self._list(kind="bundle")["items"]), [self.bundle.id])
        self.assertEqual(self._list(kind="set")["total"], 0)
        self.assertEqual(self._ids(self._list(query="anarkali")["items"]), [self.kurti.id])
        self.assertEqual(self._ids(self._call("products", {"query": "ZQ Anarkali Kurti"}, self.token)["items"]), [self.kurti.id])
        self.assertEqual(self._ids(self._list(attribute_value_ids=[self.rust.id])["items"]), [self.kurti.id])
        self.assertCountEqual(
            self._ids(self._list(min_price=400, max_price=900)["items"]), [self.kurti.id, self.sold_out.id],
        )
        self.assertNotIn(self.sold_out.id, self._ids(self._list(in_stock=True)["items"]))
        self.assertEqual(self._list(min_price=99999)["total"], 0)

    def test_sorting_and_paging(self):
        expected = [self.dupatta.id, self.sold_out.id, self.kurti.id, self.bundle.id]
        self.assertEqual(self._ids(self._list(sort="price_asc")["items"]), expected)
        self.assertEqual(self._ids(self._list(sort="price_desc")["items"]), expected[::-1])
        first = self._list(sort="price_asc", limit=2)
        second = self._list(sort="price_asc", limit=2, offset=2)
        self.assertEqual((first["total"], second["total"]), (4, 4))
        self.assertEqual(self._ids(first["items"]) + self._ids(second["items"]), expected)
        self.assertIn("facets", first)
        self.assertNotIn("facets", second)
        names = self._ids(self._list(sort="name")["items"])
        self.assertEqual(names, [self.kurti.id, self.dupatta.id, self.bundle.id, self.sold_out.id])

    def test_facets(self):
        facets = self._list()["facets"]
        colour = next(facet for facet in facets["attributes"] if facet["id"] == self.colour.id)
        self.assertCountEqual([value["name"] for value in colour["values"]], ["Rust", "Teal"])
        fabric = next(facet for facet in facets["attributes"] if facet["id"] == self.fabric.id)
        self.assertEqual([(value["name"], value["count"]) for value in fabric["values"]], [("Rayon", 1)])
        self.assertAlmostEqual(facets["price"]["min"], 170)
        self.assertAlmostEqual(facets["price"]["max"], 2550)

    def test_categories_tree_counts(self):
        categories = self._call("categories", token=self.token)["categories"]
        node = next(category for category in categories if category["id"] == self.category.id)
        self.assertEqual(node["count"], 4)

    # ── product page ──────────────────────────────────────────────────────────
    def test_variant_product_page(self):
        data = self._call("product", {"product_tmpl_id": self.kurti.id}, self.token)
        self.assertEqual(data["kind"], "variant")
        attribute_ids = [attribute["id"] for attribute in data["variants"]["attributes"]]
        self.assertEqual(attribute_ids, [self.colour.id, self.size.id])
        self.assertIn({"name": "ZQ Fabric", "value": "Rayon"}, data["highlights"])
        self.assertEqual(len(data["variants"]["variants"]), 4)
        self.assertTrue(data["combination"]["possible"])
        self.assertAlmostEqual(data["combination"]["price"], 850)
        self.assertTrue(data["combination"]["can_add"])
        self.assertTrue(data["images"])

    def test_combination_is_completed_with_hidden_attributes(self):
        teal_l = self.kurti.product_variant_ids.filtered(
            lambda p: {self.teal, self.size_l} <= set(p.product_template_attribute_value_ids.product_attribute_value_id)
        )
        # the app only sends colour + size, never the single-value fabric line
        ptavs = teal_l.product_template_attribute_value_ids.filtered(lambda v: v.attribute_id != self.fabric)
        data = self._call("product/combination", {"product_tmpl_id": self.kurti.id, "ptav_ids": ptavs.ids}, self.token)
        self.assertTrue(data["possible"])
        self.assertEqual(data["product_id"], teal_l.id)
        self.assertEqual(data["free_qty"], 50)

    def test_bundle_product_page(self):
        data = self._call("product", {"product_tmpl_id": self.bundle.id}, self.token)
        self.assertEqual(data["kind"], "bundle")
        self.assertEqual(data["bundle"]["pieces"], self.bundle_pieces)
        self.assertEqual(len(data["bundle"]["components"]), self.bundle_pieces // 3)
        self.assertAlmostEqual(data["card"]["price"], 2550)

    def test_hidden_product_not_reachable(self):
        self.assertEqual(self._refused("product", {"product_tmpl_id": self.retail_only.id}, self.token), "not_found")
        self.assertEqual(self._refused("wishlist/toggle", {"product_tmpl_id": self.retail_only.id}, self.token), "not_found")
        self.assertEqual(self._refused("cart/add", {"product_tmpl_id": self.retail_only.id}, self.token), "not_found")
        self.assertEqual(self._image(f"image/product.template/{self.retail_only.id}/256", self.token).status_code, 404)
        self.retail_only.is_published = False
        mh_token = self._login(MH_PHONE, geo=MUMBAI)
        self.assertEqual(self._refused("product", {"product_tmpl_id": self.retail_only.id}, mh_token), "not_found")

    # ── home ──────────────────────────────────────────────────────────────────
    def test_home_sections(self):
        Section = self.env["cc.textile.mobile.section"]
        Section.search([]).active = False
        Section.create({"name": "ZQ Rail", "section_type": "product_rail", "product_source": "category",
                        "category_id": self.category.id, "sequence": 1})
        Section.create({"name": "ZQ Retail Rail", "section_type": "product_rail", "product_source": "category",
                        "category_id": self.category.id, "customer_type_ids": [(6, 0, self.type_retailer.ids)]})
        Section.create({"name": "ZQ Prices", "section_type": "price_rail", "price_points": "199, abc, 999"})
        Section.create({"name": "ZQ Empty Banner", "section_type": "promo_banner"})
        Section.create({"name": "ZQ Banner", "section_type": "promo_banner", "image": picture(),
                        "link_type": "category", "link_category_id": self.category.id})
        Section.create({"name": "ZQ Carousel", "section_type": "banner_carousel", "item_ids": [
            (0, 0, {"name": "With image", "image": picture(), "link_type": "search", "link_query": "kurti"}),
            (0, 0, {"name": "No image"}),
        ]})
        sections = {block["title"]: block for block in self._call("home", token=self.token)["sections"]}
        # a promo banner without any picture becomes a text card instead of disappearing
        self.assertCountEqual(sections, ["ZQ Rail", "ZQ Prices", "ZQ Empty Banner", "ZQ Banner", "ZQ Carousel"])
        self.assertFalse(sections["ZQ Empty Banner"]["image"])
        rail = sections["ZQ Rail"]
        self.assertNotIn(self.retail_only.id, self._ids(rail["products"]))
        self.assertEqual(rail["link"], {"type": "category", "category_id": self.category.id, "title": self.category.name})
        self.assertEqual([item["link"]["max_price"] for item in sections["ZQ Prices"]["items"]], [199, 999])
        self.assertEqual(sections["ZQ Banner"]["link"]["category_id"], self.category.id)
        # slides without a picture stay, drawn as text slides
        self.assertEqual([item["title"] for item in sections["ZQ Carousel"]["items"]], ["With image", "No image"])
        self.assertFalse(sections["ZQ Carousel"]["items"][1]["image"])
        self.assertEqual(sections["ZQ Carousel"]["items"][0]["link"], {"type": "search", "query": "kurti"})
        mh_token = self._login(MH_PHONE, geo=MUMBAI)
        titles = [block["title"] for block in self._call("home", token=mh_token)["sections"]]
        self.assertIn("ZQ Retail Rail", titles)

    def test_home_discounted_and_tag_sources(self):
        Section = self.env["cc.textile.mobile.section"]
        Section.search([]).active = False
        tag = self.env["product.tag"].create({"name": "ZQ Tag"})
        self.dupatta.product_tag_ids = [(6, 0, tag.ids)]
        Section.create({"name": "ZQ Tagged", "section_type": "product_grid", "product_source": "tag", "product_tag_id": tag.id})
        Section.create({"name": "ZQ Empty Tag", "section_type": "product_grid", "product_source": "tag",
                        "product_tag_id": self.env["product.tag"].create({"name": "ZQ Unused"}).id})
        sections = {block["title"]: block for block in self._call("home", token=self.token)["sections"]}
        self.assertEqual(self._ids(sections["ZQ Tagged"]["products"]), [self.dupatta.id])
        self.assertEqual(sections["ZQ Tagged"]["link"]["tag_id"], tag.id)
        self.assertNotIn("ZQ Empty Tag", sections)

    # ── wishlist ──────────────────────────────────────────────────────────────
    def test_wishlist_toggle(self):
        on = self._call("wishlist/toggle", {"product_tmpl_id": self.kurti.id}, self.token)
        self.assertEqual(on, {"in_wishlist": True, "count": 1})
        self.assertEqual(self._ids(self._call("wishlist", token=self.token)["items"]), [self.kurti.id])
        self.assertEqual(self._call("session/status", token=self.token)["counts"]["wishlist"], 1)
        card = next(c for c in self._list()["items"] if c["id"] == self.kurti.id)
        self.assertTrue(card["in_wishlist"])
        off = self._call("wishlist/toggle", {"product_tmpl_id": self.kurti.id}, self.token)
        self.assertEqual(off, {"in_wishlist": False, "count": 0})
        self.assertEqual(self._call("wishlist", token=self.token)["items"], [])

    def test_wishlist_hides_products_no_longer_visible(self):
        self._call("wishlist/toggle", {"product_tmpl_id": self.dupatta.id}, self.token)
        self.dupatta.is_published = False
        self.assertEqual(self._call("wishlist", token=self.token)["items"], [])

    # ── images ────────────────────────────────────────────────────────────────
    def test_style_mode_plain_pictures_with_labels(self):
        """The website's 'CSS Style' watermark: normal cached pictures, the
        label painted over them by the app."""
        path = f"image/product.template/{self.kurti.id}/512"
        self.assertEqual(self._image(path).status_code, 401)
        mine = self._image(path, self.token)
        self.assertEqual(mine.status_code, 200)
        self.assertIn("private", mine.headers["Cache-Control"])
        theirs = self._image(path, self._login(MH_PHONE, geo=MUMBAI))
        self.assertEqual(mine.content, theirs.content)  # no per-customer re-rendering
        partner = self._session(self.token).partner_id
        status = self._call("session/status", token=self.token)
        self.assertEqual(status["watermark"]["mode"], "style")
        self.assertEqual(status["watermark"]["short"], f"#{partner.id}")
        card = next(c for c in self._list()["items"] if c["id"] == self.kurti.id)
        self.assertTrue(card["wm"].startswith(f"#{partner.id}"))

    def test_style_label_uses_design_number(self):
        self.kurti.name = "Design 5046 — XL — BOTTLE GREEN"
        partner = self._session(self.token).partner_id
        card = next(c for c in self._list()["items"] if c["id"] == self.kurti.id)
        self.assertEqual(card["wm"], f"#{partner.id}-5046")

    def test_baked_mode_stamps_per_customer(self):
        self.website.cc_textile_watermark_mode = "image"
        path = f"image/product.template/{self.kurti.id}/512"
        mine = self._image(path, self.token)
        theirs = self._image(path, self._login(MH_PHONE, geo=MUMBAI))
        self.assertEqual((mine.status_code, theirs.status_code), (200, 200))
        self.assertNotEqual(mine.content, theirs.content)
        self.assertNotEqual(mine.headers["ETag"], theirs.headers["ETag"])
        self.assertEqual(self._call("session/status", token=self.token)["watermark"]["mode"], "image")

    def test_image_etag_not_modified(self):
        path = f"image/product.template/{self.kurti.id}/256"
        first = self._image(path, self.token)
        headers = {**self._headers(self.token), "If-None-Match": first.headers["ETag"]}
        again = self.url_open("/fabtoryx/shop/v1/" + path, headers=headers)
        self.assertEqual(again.status_code, 304)

    def test_image_access_rules(self):
        self.assertEqual(self._image(f"image/res.partner/{self.mh_customer.id}/128", self.token).status_code, 404)
        self.assertEqual(self._image(f"image/res.users/{self.env.uid}/128", self.token).status_code, 404)
        self.assertEqual(self._image("image/product.template/999999999/256", self.token).status_code, 404)
        self.category.image_1920 = picture()
        self.assertEqual(self._image(f"image/product.public.category/{self.category.id}/256", self.token).status_code, 200)
