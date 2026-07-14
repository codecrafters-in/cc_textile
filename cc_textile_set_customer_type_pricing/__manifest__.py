{
    "name": "CC Textile Set Customer Type Pricing",
    "summary": "Customer type price matrix for textile sets and bundles",
    "version": "19.0.1.1.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_customer_type_pricing",
        "cc_textile_set_builder",
    ],
    "data": [
        "security/ir.model.access.csv",
        "wizard/set_option_customer_type_price_wizard_views.xml",
        "views/cc_textile_bundle_views.xml",
        "views/cc_textile_set_views.xml",
    ],
    "auto_install": True,
    "installable": True,
    "application": False,
}
