from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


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
        self.assertNotIn('name="product_id"', list_view.arch_db)
        self.assertIn('default_order="visit_datetime desc"', list_view.arch_db)
