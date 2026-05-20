from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.cc_textile_website_product_tracking.controllers.main import WebsiteSaleProductTracking
from odoo.addons.website_sale.tests.common import MockRequest


@tagged("post_install", "-at_install")
class TestProductVisitReport(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].search([], limit=1)
        cls.partner = cls.env["res.partner"].create({
            "name": "Product Visit Customer",
        })
        cls.visitor = cls.env["website.visitor"].create({
            "access_token": str(cls.partner.id),
            "website_id": cls.website.id,
        })
        cls.product_tmpl = cls.env["product.template"].create({
            "name": "Product Visit Test Product",
            "sale_ok": True,
            "website_published": True,
        })
        cls.product = cls.product_tmpl.product_variant_id
        cls.website_sale_controller = WebsiteSaleProductTracking()

    def test_product_visit_fields_are_standard_track_related_fields(self):
        track = self.env["website.track"].create({
            "visitor_id": self.visitor.id,
            "product_id": self.product.id,
        })

        self.assertEqual(track.partner_id, self.partner)
        self.assertEqual(track.product_tmpl_id, self.product_tmpl)

    def test_product_visit_action_filters_products_and_groups_by_visitor(self):
        action = self.env.ref("cc_textile_website_product_tracking.cc_textile_product_visit_action")

        self.assertEqual(action.res_model, "website.track")
        self.assertEqual(action.view_mode, "list")
        self.assertEqual(safe_eval(action.domain), [("product_id", "!=", False)])
        self.assertTrue(safe_eval(action.context).get("search_default_group_by_visitor"))

    def test_product_visit_list_shows_template_not_variant(self):
        list_view = self.env.ref("cc_textile_website_product_tracking.cc_textile_product_visit_view_list")

        self.assertIn('name="visitor_id"', list_view.arch_db)
        self.assertIn('name="partner_id"', list_view.arch_db)
        self.assertIn('name="product_tmpl_id"', list_view.arch_db)
        self.assertIn('name="visit_datetime"', list_view.arch_db)
        self.assertIn('name="cc_textile_open_count"', list_view.arch_db)
        self.assertIn('name="cc_textile_time_spent_hours"', list_view.arch_db)
        self.assertIn('widget="float_time"', list_view.arch_db)
        self.assertNotIn('name="product_id"', list_view.arch_db)
        self.assertIn('default_order="visit_datetime desc"', list_view.arch_db)

    def test_product_time_spent_accumulates_on_latest_visit(self):
        existing_tracks = self.env["website.track"].search([])

        with MockRequest(self.env, website=self.website):
            self.website_sale_controller.products_recently_viewed_update(
                self.product.id,
                time_spent_seconds=90,
                cc_textile_open_count=1,
            )

        track = self.env["website.track"].search([
            ("id", "not in", existing_tracks.ids),
            ("product_id", "=", self.product.id),
        ], limit=1)
        self.assertTrue(track)
        self.assertAlmostEqual(track.cc_textile_time_spent_hours, 90 / 3600, places=6)
        self.assertEqual(track.cc_textile_open_count, 1)

        with MockRequest(self.env, website=self.website):
            self.website_sale_controller.products_recently_viewed_update(
                self.product.id,
                time_spent_seconds=30,
            )

        track.invalidate_recordset(["cc_textile_time_spent_hours"])
        self.assertAlmostEqual(track.cc_textile_time_spent_hours, 120 / 3600, places=6)
        self.assertEqual(track.cc_textile_open_count, 1)

    def test_product_time_spent_ignores_invalid_values_and_clamps_large_values(self):
        self.assertEqual(self.website_sale_controller._get_time_spent_hours("not-a-number"), 0.0)
        self.assertEqual(self.website_sale_controller._get_time_spent_hours(-1), 0.0)
        self.assertEqual(self.website_sale_controller._get_open_count("not-a-number"), 0)
        self.assertEqual(self.website_sale_controller._get_open_count(9999), 1)
        self.assertAlmostEqual(
            self.website_sale_controller._get_time_spent_hours(9999),
            self.website_sale_controller.MAX_TIME_SPENT_SECONDS / 3600,
        )

    def test_product_time_only_update_does_not_create_standard_visit(self):
        with MockRequest(self.env, website=self.website):
            visitor = self.env["website.visitor"]._get_visitor_from_request(force_create=True)
            track = self.env["website.track"].create({
                "visitor_id": visitor.id,
                "product_id": self.product.id,
            })
            track.visit_datetime = "2026-01-01 00:00:00"
            existing_tracks = self.env["website.track"].search([])
            self.website_sale_controller.products_recently_viewed_update(
                self.product.id,
                time_spent_seconds=60,
            )

        self.assertEqual(self.env["website.track"].search_count([
            ("id", "not in", existing_tracks.ids),
        ]), 0)
        track.invalidate_recordset(["cc_textile_time_spent_hours", "cc_textile_open_count"])
        self.assertAlmostEqual(track.cc_textile_time_spent_hours, 60 / 3600, places=6)
        self.assertEqual(track.cc_textile_open_count, 0)
