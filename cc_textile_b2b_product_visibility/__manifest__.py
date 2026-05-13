{
    "name": "CC Textile B2B Product Visibility",
    "summary": "Customer type based website product visibility for textile sets and bundles",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_customer_approval",
        "cc_textile_set_builder",
    ],
    "data": [
        "views/product_template_views.xml",
        "views/cc_textile_set_views.xml",
        "views/cc_textile_bundle_views.xml",
        "views/cc_textile_set_build_wizard_views.xml",
        "views/cc_textile_bundle_build_wizard_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "auto_install": True,
    "installable": True,
    "application": False,
}
