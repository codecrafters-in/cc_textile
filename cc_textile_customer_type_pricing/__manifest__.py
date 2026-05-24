{
    "name": "CC Textile Customer Type Pricing",
    "summary": "Customer type price matrix for products backed by Odoo pricelists",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_customer_approval",
    ],
    "data": [
        "security/ir.model.access.csv",
        "wizard/customer_type_price_wizard_views.xml",
        "wizard/variant_customer_type_price_wizard_views.xml",
        "views/product_template_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cc_textile_customer_type_pricing/static/src/js/variant_customer_type_price_matrix_field.js",
            "cc_textile_customer_type_pricing/static/src/xml/variant_customer_type_price_matrix_field.xml",
            "cc_textile_customer_type_pricing/static/src/scss/variant_customer_type_price_matrix.scss",
        ],
    },
    "installable": True,
    "application": False,
}
