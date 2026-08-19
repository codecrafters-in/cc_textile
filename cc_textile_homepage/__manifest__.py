{
    "name": "CC Textile Homepage",
    "summary": "Mobile-first, editable homepage blocks for the CC Textile storefront",
    "description": """
CC Textile Homepage
===================
The storefront landing page, built out of ordinary website blocks so the whole
thing stays editable from Website > Edit:

* Hero carousel (real Bootstrap carousel — slides can be added, reordered and
  restyled from the builder).
* Trust strip, category grid, fabric rail, curated collection rail, bulk-offer
  banner, "built for your business" and "how it works".
* Two product carousels wired to the standard dynamic-product filters, so
  pricing rules (customer-type pricing, agent price hiding) keep applying.

Every tile links to /shop by default; an admin points each one at a filtered
shop URL from the builder's link editor. See docs/HOMEPAGE.md.

The page content lives in the database. `Website > Configuration > Reset
Homepage Layout` rewrites it from the reference layout shipped here.
    """,
    "version": "19.0.2.0.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "website_sale",
        "cc_textile_set_builder",
        "cc_textile_b2b_product_visibility",
    ],
    "data": [
        "views/homepage_snippets.xml",
        "views/homepage_layout.xml",
        "views/snippets.xml",
        "views/homepage_builder_actions.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "cc_textile_homepage/static/src/scss/homepage.scss",
        ],
    },
    "installable": True,
    "application": False,
}
