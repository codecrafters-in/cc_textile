{
    "name": "CC Textile Mobile Shop",
    "summary": "Customer shop API for the Fabtoryx app: WhatsApp OTP login, home-state GPS fence, watermarked images",
    "description": """
The customer half of the Fabtoryx mobile app. A portal customer signs in with
their WhatsApp number + OTP and gets the same shop the website shows them --
same visibility (customer type / state / design-family covers), same
customer-type pricing, same trial / agent / approval rules, same cart and the
same Order Now confirmation -- through a small JSON API.

Why a separate API instead of the website session:

  * The app must prove *where* the customer is. A customer whose state has a
    geo fence (Gujarat out of the box) can only sign in and browse from inside
    that state; the app reports GPS on login, on resume and every few minutes,
    and the server refuses every shop call when the last fix is stale, mocked
    or outside the fence.
  * Images are only ever served watermarked with the customer's name and id,
    behind the session token -- never as public /web/image URLs.

Every shop endpoint runs as a real logged-in *website* request for the
customer (custom ``fabtoryx_shop`` auth + ``website=True``), so request.website,
request.pricelist and request.cart behave exactly like on /shop and every
cc_textile rule that hangs off them applies unchanged. Cart writes go through
the website's own (fully extended) /shop/cart/add and /shop/order/confirm
controllers.

Endpoints live under /fabtoryx/shop/v1/. The database is picked with the
``X-Odoo-Database`` header (or ``db`` in the login body).

The brand, look, announcement strip and home widgets live on one
"Customer App" record (Website > Configuration > Customer App > App Setup).
They can be set by hand, with "Quick start", or by Claude through the config
API -- see doc/customer_app.md and doc/claude_setup_guide.md.

For local development without Interakt set
``cc_textile_mobile_shop.dev_fixed_code`` (e.g. 123456): OTP sends are skipped
and that code is accepted. Never leave it set in production.
""",
    "version": "19.0.1.1.0",
    "category": "Website/eCommerce",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "website_sale_wishlist",
        "cc_textile_whatsapp_login",
        "cc_textile_theme",
        "cc_textile_b2b_product_visibility",
        "cc_textile_set_customer_type_pricing",
        "cc_textile_design_family",
        "cc_textile_trial_access",
        "cc_textile_website_agent",
        "cc_textile_website_order_now",
        "cc_textile_website_min_order",
        "cc_textile_website_transport_partner",
        "cc_textile_website_watermark",
    ],
    "data": [
        "security/security.xml",
        "security/ir.model.access.csv",
        "data/geo_fence_data.xml",
        "views/geo_fence_views.xml",
        "views/mobile_session_views.xml",
        "views/mobile_section_views.xml",
        "views/mobile_app_views.xml",
        "views/res_config_settings_views.xml",
        "views/menus.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
