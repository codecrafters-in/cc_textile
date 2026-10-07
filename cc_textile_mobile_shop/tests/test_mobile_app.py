import base64
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import picture


@tagged("post_install", "-at_install")
class TestMobileAppConfig(TransactionCase):
    """The config API Claude uses, quick start and the backend preview."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.App = cls.env["cc.textile.mobile.app"]
        cls.app = cls.App._get_app()
        all_types = cls.env["cc.textile.customer.type"].search([])
        cls.category = cls.env["product.public.category"].create({"name": "ZQ Config Category", "image_1920": picture()})
        cls.empty_category = cls.env["product.public.category"].create({"name": "ZQ Config Empty"})
        cls.tag = cls.env["product.tag"].create({"name": "ZQ Festive"})
        common = {
            "sale_ok": True, "is_published": True, "type": "consu",
            "public_categ_ids": [Command.set(cls.category.ids)],
            "cc_textile_visible_customer_type_ids": [Command.set(all_types.ids)],
        }
        cls.kurti = cls.env["product.template"].create({**common, "name": "ZQ Config Kurti", "list_price": 450,
                                                         "image_1920": picture(), "product_tag_ids": [Command.set(cls.tag.ids)]})
        cls.hidden = cls.env["product.template"].create({**common, "name": "ZQ Config Draft", "is_published": False})
        cls.future = (fields.Datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")

    def _apply(self, config, **kwargs):
        return self.App.fabtoryx_apply_config(config, **kwargs)

    def _good_config(self):
        return {
            "brand": {"app_name": "ZQ Textiles", "tagline": "Wholesale kurtis", "support_whatsapp": "+919800011122"},
            "look": {"theme_preset": "maroon", "card_style": "square", "corner_radius": "medium"},
            "announcements": [{"message": "Diwali sale is live"}],
            "sections": [
                {"type": "hero", "title": "Diwali edit", "cta_label": "Shop now",
                 "image": {"from": "product", "id": self.kurti.id}, "link": {"type": "tag", "tag_id": self.tag.id}},
                {"type": "category_circles", "title": "Shop by category"},
                {"type": "countdown", "title": "Sale ends in", "ends_at": self.future, "link": {"type": "all"}},
                {"type": "product_tabs", "title": "Trending", "items": [
                    {"title": "New", "product_source": "newest"},
                    {"title": "Festive", "product_source": "tag", "link": {"type": "tag", "tag_id": self.tag.id}},
                ]},
                {"type": "image_tiles", "title": "Explore", "items": [
                    {"title": "Kurtis", "link": {"type": "category", "category_id": self.category.id}},
                    {"title": "Bundles", "link": {"type": "bundles"}},
                ]},
                {"type": "promises", "items": [{"icon": "truck", "title": "Pan-India"}, {"icon": "rupee", "title": "Best prices"}]},
                {"type": "featured_product", "title": "Pick of the week", "product_id": self.kurti.id},
                {"type": "testimonials", "items": [{"title": "Asha", "subtitle": "Pune", "body": "Great quality", "rating": 5}]},
                {"type": "product_rail", "title": "Picked", "product_source": "manual", "product_ids": [self.kurti.id]},
                {"type": "whatsapp_cta", "title": "Need help?"},
                {"type": "product_carousel", "product_source": "tag", "tag_id": self.tag.id},
            ],
        }

    def test_catalogue_summary(self):
        summary = self.App.fabtoryx_catalogue_summary()
        category = next(c for c in summary["categories"] if c["id"] == self.category.id)
        self.assertEqual(category["product_count"], 1)
        self.assertTrue(category["has_image"])
        self.assertNotIn(self.empty_category.id, [c["id"] for c in summary["categories"]])
        self.assertIn(self.tag.id, [t["id"] for t in summary["tags"]])
        self.assertIn("hero", summary["widgets"])
        self.assertIn("truck", summary["icons"])
        self.assertIn("maroon", summary["palette"])
        self.assertIn("sections", summary["current_config"])

    def test_dry_run_writes_nothing(self):
        before = self.app.with_context(active_test=False).section_ids
        result = self._apply(self._good_config())
        self.assertTrue(result["ok"], result["errors"])
        self.assertTrue(result["summary"]["dry_run"])
        self.assertIn("Diwali edit", result["preview_html"])
        self.assertEqual(self.app.with_context(active_test=False).section_ids, before)
        self.assertNotEqual(self.app.app_name, "ZQ Textiles")

    def test_apply_replace_and_round_trip(self):
        old = self.app.section_ids
        result = self._apply(self._good_config(), dry_run=False)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(self.app.app_name, "ZQ Textiles")
        self.assertEqual(self.app.accent_color, "#9F1239")
        self.assertEqual(self.app.card_style, "square")
        self.assertTrue(all(not section.active for section in old))
        self.assertEqual(self.app.section_ids.mapped("section_type")[:3], ["hero", "category_circles", "countdown"])
        hero = self.app.section_ids[0]
        self.assertEqual(hero.image_product_id, self.kurti)
        self.assertEqual(hero.link_tag_id, self.tag)
        self.assertEqual(self.app._active_announcements().mapped("message"), ["Diwali sale is live"])
        exported = self.App.fabtoryx_export_config()
        self.assertEqual([s["type"] for s in exported["sections"]], [s["type"] for s in self._good_config()["sections"]])
        self.assertTrue(all(s["status"] == "Shows" for s in exported["sections"]))
        tabs = next(s for s in exported["sections"] if s["type"] == "product_tabs")
        self.assertEqual([i["product_source"] for i in tabs["items"]], ["newest", "tag"])

    def test_append_keeps_existing(self):
        self._apply(self._good_config(), dry_run=False)
        count = len(self.app.section_ids)
        result = self._apply({"sections": [{"type": "text_banner", "title": "Free transport over 10k"}]},
                             mode="append", dry_run=False)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(len(self.app.section_ids), count + 1)
        self.assertEqual(self.app.section_ids.sorted("sequence")[-1].name, "Free transport over 10k")

    def test_validation_errors(self):
        config = {
            "look": {"accent_color": "red", "card_style": "round"},
            "sections": [
                {"type": "carousel3d"},
                {"type": "hero"},
                {"type": "featured_product", "product_id": self.hidden.id},
                {"type": "product_rail", "product_source": "category", "category_id": 999999},
                {"type": "countdown", "title": "Over", "ends_at": "2020-01-01 00:00:00"},
                {"type": "promises", "items": [{"icon": "rocket", "title": "Fast"}]},
                {"type": "image_tiles", "items": [{"title": "A"}, {"title": "B", "link": {"type": "category", "category_id": self.category.id}}]},
                {"type": "hero", "title": "x", "image": {"url": "https://example.com/a.jpg"}},
                {"type": "price_rail", "price_points": []},
            ],
        }
        result = self._apply(config, dry_run=False)
        self.assertFalse(result["ok"])
        text = "\n".join(result["errors"])
        for expected in ("accent_color", "card_style", "type must be one of", "'title' is required",
                         f"product {self.hidden.id} does not exist or is not published", "category 999999 does not exist",
                         "ends_at is in the past", "icon must be one of", "needs 2-4 items", "needs a link",
                         "remote image URLs are not fetched", "price_points"):
            self.assertIn(expected, text)
        self.assertNotEqual(self.app.accent_color, "red")

    def test_image_upload_rules(self):
        good = picture().decode()
        result = self._apply({"sections": [{"type": "hero", "title": "Up", "image": {"data": "data:image/png;base64," + good}}]},
                             dry_run=False)
        self.assertTrue(result["ok"], result["errors"])
        self.assertTrue(self.app.section_ids[0].image)
        not_image = base64.b64encode(b"hello world").decode()
        result = self._apply({"sections": [{"type": "hero", "title": "Bad", "image": {"data": not_image}}]})
        self.assertIn("not a picture", "\n".join(result["errors"]))
        result = self._apply({"sections": [{"type": "hero", "title": "Bad", "image": {"data": "%%%"}}]})
        self.assertIn("not valid base64", "\n".join(result["errors"]))

    def test_warnings_do_not_block(self):
        result = self._apply({"look": {"accent_color": "#123456"},
                              "sections": [{"type": "text_banner", "title": "Hi"},
                                           {"type": "countdown", "title": "A", "ends_at": self.future},
                                           {"type": "countdown", "title": "B", "ends_at": self.future}],
                              "extra": 1})
        self.assertTrue(result["ok"], result["errors"])
        warnings = "\n".join(result["warnings"])
        self.assertIn("not from the palette", warnings)
        self.assertIn("More than one countdown", warnings)
        self.assertIn("Ignored unknown keys", warnings)

    def test_only_managers(self):
        clerk = new_test_user(self.env, login="zq_clerk", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.App.with_user(clerk).fabtoryx_catalogue_summary()
        with self.assertRaises(AccessError):
            self.App.with_user(clerk).fabtoryx_apply_config({"sections": []})
        manager = new_test_user(self.env, login="zq_app_manager", groups="base.group_user,cc_textile_mobile_shop.group_app_manager")
        self.assertTrue(self.App.with_user(manager).fabtoryx_apply_config({"sections": []})["ok"])
        designer = new_test_user(self.env, login="zq_designer", groups="base.group_user,website.group_website_designer")
        self.assertTrue(designer.has_group("cc_textile_mobile_shop.group_app_manager"))

    def test_quick_start(self):
        self.app.action_quick_start()
        kinds = self.app.section_ids.mapped("section_type")
        self.assertEqual(kinds[0], "hero")
        for kind in ("category_circles", "promises", "product_tabs", "product_grid", "recently_viewed"):
            self.assertIn(kind, kinds)
        self.assertTrue(all(section.status == "Shows" for section in self.app.section_ids))

    def test_status_and_preview(self):
        Section = self.env["cc.textile.mobile.section"]
        ended = Section.create({"name": "Old sale", "section_type": "countdown",
                                "ends_at": fields.Datetime.now() - timedelta(hours=1)})
        no_tag = Section.create({"name": "Tagless", "section_type": "product_rail", "product_source": "tag"})
        self.assertEqual(ended.app_id, self.app)
        self.assertIn("ended", ended.status)
        self.assertIn("tag", no_tag.status)
        self.assertGreaterEqual(self.app.attention_count, 2)
        self.assertIn("Old sale", str(self.app.preview_html))

    def test_announcement_windows(self):
        Announcement = self.env["cc.textile.mobile.announcement"]
        now = fields.Datetime.now()
        Announcement.create({"message": "ZQ live"})
        Announcement.create({"message": "ZQ future", "date_start": now + timedelta(days=1)})
        Announcement.create({"message": "ZQ past", "date_end": now - timedelta(days=1)})
        Announcement.create({"message": "ZQ off", "active": False})
        messages = self.app._active_announcements().mapped("message")
        self.assertIn("ZQ live", messages)
        self.assertFalse({"ZQ future", "ZQ past", "ZQ off"} & set(messages))

    def test_brand_name_fallback(self):
        self.app.app_name = False
        self.assertEqual(self.app._brand_name(), self.app.website_id.company_id.name)
        self.app.app_name = "ZQ Brand"
        self.assertEqual(self.app.display_title, "ZQ Brand")
