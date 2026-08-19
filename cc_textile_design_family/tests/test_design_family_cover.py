from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.website_sale.tests.common import MockRequest

from .test_design_family import TestTextileDesignFamily


@tagged('post_install', '-at_install', 'cc_textile_design_family')
class TestTextileDesignCover(TestTextileDesignFamily):
    """One card per design in the shop grid, the search and the snippets.

    Reuses the fixture from :class:`TestTextileDesignFamily`: three published
    single-variant kits of the same design in Pink / Rust / Firozi.
    """

    # ------------------------------------------------------------------
    # Which sibling is the cover
    # ------------------------------------------------------------------

    def test_a_product_outside_any_group_is_its_own_cover(self):
        self.assertTrue(self.pink.cc_textile_design_is_cover)

    def test_only_the_first_member_is_the_cover(self):
        self._create_group(self.kits)

        self.assertTrue(self.pink.cc_textile_design_is_cover)
        self.assertFalse(self.rust.cc_textile_design_is_cover)
        self.assertFalse(self.firozi.cc_textile_design_is_cover)

    def test_linking_a_sibling_demotes_it_without_touching_it(self):
        """The group flips together, not just the product that was edited."""
        self.pink.action_cc_textile_link_design()
        self.pink.cc_textile_design_ids = [
            Command.create({'product_tmpl_id': self.rust.id}),
        ]

        self.assertTrue(self.pink.cc_textile_design_is_cover)
        self.assertFalse(self.rust.cc_textile_design_is_cover)

    def test_reordering_moves_the_cover(self):
        group = self._create_group(self.kits)
        rust_member = group.member_ids.filtered(
            lambda member: member.product_tmpl_id == self.rust
        )
        rust_member.sequence = 0

        self.assertTrue(self.rust.cc_textile_design_is_cover)
        self.assertFalse(self.pink.cc_textile_design_is_cover)

    def test_unpublishing_the_cover_promotes_the_next_sibling(self):
        """A design must not vanish from the shop because its cover was hidden."""
        self._create_group(self.kits)
        self.pink.is_published = False

        self.assertFalse(self.pink.cc_textile_design_is_cover)
        self.assertTrue(self.rust.cc_textile_design_is_cover)
        self.assertFalse(self.firozi.cc_textile_design_is_cover)

    def test_republishing_the_first_member_takes_the_cover_back(self):
        self._create_group(self.kits)
        self.pink.is_published = False
        self.pink.is_published = True

        self.assertTrue(self.pink.cc_textile_design_is_cover)
        self.assertFalse(self.rust.cc_textile_design_is_cover)

    def test_archiving_the_cover_promotes_the_next_sibling(self):
        self._create_group(self.kits)
        self.pink.active = False

        self.assertTrue(self.rust.cc_textile_design_is_cover)

    def test_a_group_with_nothing_published_still_names_one_cover(self):
        """Never leave a group with no cover: the flag must stay a partition."""
        self._create_group(self.kits)
        self.kits.is_published = False

        covers = self.kits.filtered('cc_textile_design_is_cover')
        self.assertEqual(covers, self.pink)

    def test_removing_a_member_makes_it_its_own_cover_again(self):
        group = self._create_group(self.kits)
        group.member_ids.filtered(
            lambda member: member.product_tmpl_id == self.rust
        ).unlink()

        self.assertTrue(self.rust.cc_textile_design_is_cover)
        self.assertTrue(self.pink.cc_textile_design_is_cover)
        self.assertFalse(self.firozi.cc_textile_design_is_cover)

    def test_a_product_listed_in_two_rows_is_counted_once(self):
        """Colour row + size row for the same product must not split the group."""
        group = self._create_group(self.kits)
        group.member_ids = [Command.create({
            'product_tmpl_id': self.pink.id, 'kind': 'size', 'sequence': 40,
        })]

        self.assertTrue(self.pink.cc_textile_design_is_cover)
        self.assertFalse(self.rust.cc_textile_design_is_cover)

    # ------------------------------------------------------------------
    # What the listings actually return
    # ------------------------------------------------------------------

    def test_the_shop_domain_returns_one_product_per_design(self):
        self._create_group(self.kits)
        domain = self.env['website'].get_current_website().sale_product_domain()

        listed = self.env['product.template'].search(domain).filtered(
            lambda template: template in self.kits
        )

        self.assertEqual(listed, self.pink)

    def test_an_unlinked_product_still_reaches_the_shop(self):
        """The domain must only collapse groups, never hide loose products."""
        self._create_group(self.pink | self.rust)
        domain = self.env['website'].get_current_website().sale_product_domain()

        listed = self.env['product.template'].search(domain).filtered(
            lambda template: template in self.kits
        )

        self.assertEqual(listed, self.pink | self.firozi)

    def test_hidden_siblings_keep_their_own_page(self):
        """The Colour/Size row links to them, so they must stay reachable.

        ``sale_product_domain`` is the *listing* domain; the product page has
        its own published/visibility gate and must be unaffected.
        """
        self._create_group(self.kits)

        self.assertTrue(self.rust.website_published)
        self.assertTrue(
            self.rust._cc_textile_is_visible_for_current_website_customer()
        )

    # ------------------------------------------------------------------
    # The snippets themselves
    #
    # A snippet filter fetches records two different ways and only one of them
    # goes through ``_get_products``; these drive both for real rather than
    # asserting on a domain. See website_snippet_filter.py in this module.
    # ------------------------------------------------------------------

    def _snippet_product_names(self, snippet_filter):
        website = self.env['website'].get_current_website()
        with MockRequest(self.env, website=website):
            rows = snippet_filter._prepare_values(limit=16)
        return {
            row['_record'].product_tmpl_id.display_name
            for row in rows
            if row.get('_record')
        }

    def test_the_products_snippet_shows_one_card_per_design(self):
        """"Newest Products" is an ir.filters, so it never calls _get_products."""
        self._create_group(self.kits)
        snippet_filter = self.env.ref('website_sale.dynamic_filter_newest_products')

        names = self._snippet_product_names(snippet_filter)

        self.assertIn(self.pink.display_name, names)
        self.assertNotIn(self.rust.display_name, names)
        self.assertNotIn(self.firozi.display_name, names)

    def test_a_design_grid_style_filter_shows_one_card_per_design(self):
        """The shape the theme's Design Grid uses: its own ir.filters."""
        design_filter = self.env['ir.filters'].create({
            'name': 'Test Design Grid',
            'model_id': 'product.product',
            'domain': repr([('website_published', '=', True)]),
            'context': '{}',
            'sort': '["create_date desc"]',
        })
        snippet_filter = self.env['website.snippet.filter'].create({
            'name': 'Test Design Grid',
            'filter_id': design_filter.id,
            'field_names': 'display_name,image_512',
            'limit': 16,
        })
        self._create_group(self.kits)

        names = self._snippet_product_names(snippet_filter)

        self.assertIn(self.pink.display_name, names)
        self.assertNotIn(self.rust.display_name, names)

    def test_an_unlinked_product_still_reaches_the_snippets(self):
        self._create_group(self.pink | self.rust)
        snippet_filter = self.env.ref('website_sale.dynamic_filter_newest_products')

        names = self._snippet_product_names(snippet_filter)

        self.assertIn(self.pink.display_name, names)
        self.assertIn(self.firozi.display_name, names)
        self.assertNotIn(self.rust.display_name, names)
