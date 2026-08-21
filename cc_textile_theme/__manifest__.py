{
    "name": "CC Textile Theme",
    "summary": "Myntra-style mobile-first storefront theme for CC Textile (one module)",
    "description": """
CC Textile Theme
================
A fashion-ecommerce look & feel for the CC Textile B2B storefront:

* Elegant ethnic palette (deep maroon + gold on cream), Bootstrap-first, minimal custom CSS.
* App-like mobile experience with a fixed bottom navigation (Home, Shop, Wishlist, Cart, Account).
* Restyled shop grid (Myntra cards), product page and cart.
* Amazon/Flipkart-style "My Account" dashboard that aggregates every existing feature
  (B2B approval status & form, orders with order-now approval badges, invoices, quotations,
  addresses, wishlist).

The theme only restyles and arranges existing pieces; it does not fork business logic. Agent
price-hiding, image watermarking, the B2B approval gate, set/bundle selectors and the "Order Now"
checkout keep working exactly as before.
    """,
    "version": "19.0.1.5.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "website_sale",
        "website_sale_wishlist",
        "cc_textile_homepage",
        "cc_textile_website_agent",
        "cc_textile_customer_approval",
        "cc_textile_website_order_now",
    ],
    "data": [
        "security/ir.model.access.csv",
        "data/bottom_nav_data.xml",
        "data/design_of_day_data.xml",
        "views/bottom_nav_views.xml",
        "views/snippets/design_of_day_templates.xml",
        "views/snippets/cc_blocks.xml",
        "views/snippets/snippets.xml",
        "views/layout.xml",
        "views/translate_widget.xml",
        "views/mobile_header.xml",
        "views/shop.xml",
        "views/cart.xml",
        "views/portal_account.xml",
    ],
    "assets": {
        "web._assets_primary_variables": [
            # Appended after website's primary variables so o-make-palette /
            # $o-color-palettes / $o-selected-color-palettes-names already exist.
            "cc_textile_theme/static/src/scss/primary_variables.scss",
        ],
        "web.assets_frontend": [
            "cc_textile_theme/static/src/scss/theme.scss",
            # "Image Shape" styling for the Key Images snippet (square /
            # horizontal / vertical). Frontend so it shows in the editor iframe
            # and on the live site.
            "cc_textile_theme/static/src/scss/key_images.scss",
            # CC Carousel + CC Category blocks (views/snippets/cc_blocks.xml).
            "cc_textile_theme/static/src/scss/cc_blocks.scss",
            "cc_textile_theme/static/src/js/bottom_nav.js",
            # Design Grid: extends the dynamic-snippet search domain with the
            # "Show variants" toggle (runs on the frontend and in the editor iframe).
            "cc_textile_theme/static/src/js/design_grid.js",
        ],
        # Design Grid "Show variants" option (website builder UI).
        "website.website_builder_assets": [
            "cc_textile_theme/static/src/website_builder/**/*",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
