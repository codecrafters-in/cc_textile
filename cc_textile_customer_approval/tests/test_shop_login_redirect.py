import re
from urllib.parse import parse_qs, urlparse

from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install", "cc_textile_customer_approval")
class TestShopLoginRedirect(HttpCase):
    """A logged-out visitor must reach the login page from any shop URL.

    Core already redirects from the shop controllers, but a shop URL carrying a
    record (``/shop/category/<slug>``, ``/shop/<product>``) is resolved -- and
    turned into a 404 on access error -- before those controllers run, so the
    guard has to sit earlier in the dispatch stack.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].search([], limit=1)
        cls.website.ecommerce_access = "logged_in"
        cls.category = cls.env["product.public.category"].create({
            "name": "Bundles Only Kurti",
        })
        cls.product = cls.env["product.template"].create({
            "name": "Login Redirect Kurti",
            "sale_ok": True,
            "is_published": True,
            "public_categ_ids": [(6, 0, cls.category.ids)],
        })
        slug = cls.env["ir.http"]._slug
        cls.category_url = "/shop/category/%s" % slug(cls.category)
        cls.product_url = "/shop/%s" % slug(cls.product)

    def _assert_redirects_to_login(self, url, expected_redirect):
        response = self.url_open(url, allow_redirects=False)
        self.assertIn(
            response.status_code,
            (301, 302, 303, 307, 308),
            "%s should redirect a logged-out visitor, got %s"
            % (url, response.status_code),
        )
        location = urlparse(response.headers["Location"])
        self.assertEqual(location.path, "/web/login")
        self.assertEqual(
            parse_qs(location.query).get("redirect"), [expected_redirect]
        )

    def test_shop_home_redirects_to_login(self):
        self._assert_redirects_to_login("/shop", "/shop")

    def test_shop_query_string_is_kept_for_after_login(self):
        self._assert_redirects_to_login(
            "/shop?search=kurti&order=name+asc",
            "/shop?search=kurti&order=name+asc",
        )

    def test_shop_category_redirects_to_login_instead_of_404(self):
        self._assert_redirects_to_login(self.category_url, self.category_url)

    def test_shop_product_redirects_to_login_instead_of_404(self):
        self._assert_redirects_to_login(self.product_url, self.product_url)

    def test_unknown_shop_url_redirects_to_login(self):
        self._assert_redirects_to_login(
            "/shop/category/does-not-exist-999",
            "/shop/category/does-not-exist-999",
        )

    def test_logged_in_customer_is_not_sent_back_to_the_shop(self):
        """The gate must not bounce an unapproved customer in a loop."""
        new_test_user(
            self.env,
            login="cc_textile_shop_gate_portal",
            groups="base.group_portal",
            password="password",
        )
        self.authenticate("cc_textile_shop_gate_portal", "password")
        response = self.url_open(self.category_url, allow_redirects=False)
        self.assertEqual(response.status_code, 303)
        location = urlparse(response.headers["Location"])
        self.assertEqual(location.path, "/web/login")

        response = self.url_open(
            response.headers["Location"], allow_redirects=False
        )
        self.assertEqual(
            urlparse(response.headers["Location"]).path, "/my/account"
        )

    def _login_form_post(self, login, password, redirect):
        page = self.url_open("/web/login?redirect=%s" % redirect).text
        csrf = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', page)
        self.assertTrue(csrf, "no csrf token on the login page")
        return self.url_open(
            "/web/login",
            data={
                "login": login,
                "password": password,
                "redirect": redirect,
                "csrf_token": csrf.group(1),
            },
            allow_redirects=False,
        )

    def test_approved_customer_lands_on_the_shop_url_they_asked_for(self):
        user = new_test_user(
            self.env,
            login="cc_textile_shop_gate_approved",
            groups="base.group_portal",
            password="password",
        )
        user.partner_id.write({
            "cc_textile_details_submitted": True,
            "cc_textile_approval_state": "approved",
        })
        response = self._login_form_post(
            "cc_textile_shop_gate_approved", "password", self.category_url
        )
        self.assertEqual(
            urlparse(response.headers["Location"]).path, self.category_url
        )

    def test_shop_filter_query_with_repeated_params(self):
        url = "%s?attribute_values=1-6&attribute_values=7-2" % self.category_url
        self._assert_redirects_to_login(url, url)

    def test_bare_category_url_with_filters_redirects_to_login(self):
        url = "/shop/category?attribute_values=1-6&attribute_values=7-2"
        self._assert_redirects_to_login(url, url)

    def test_shop_url_with_a_trailing_typo_redirects_to_login(self):
        self._assert_redirects_to_login("/shop/nonsense/path", "/shop/nonsense/path")

    def test_urls_outside_the_shop_are_left_alone(self):
        """The gate must not swallow the rest of the site's 404s."""
        response = self.url_open("/shopping-list-typo", allow_redirects=False)
        self.assertEqual(response.status_code, 404)
