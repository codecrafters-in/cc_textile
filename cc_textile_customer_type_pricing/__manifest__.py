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
        "views/product_template_views.xml",
    ],
    "installable": True,
    "application": False,
}
