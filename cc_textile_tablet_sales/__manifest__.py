{
    "name": "CC Textile Tablet Sales",
    "summary": "Touch-friendly tablet sales flow for textile wholesale orders",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "sale_management",
        "sale_stock",
        "website_sale_stock",
        "barcodes",
        "cc_textile_customer_approval",
        "cc_textile_b2b_product_visibility",
        "cc_textile_set_builder",
        "cc_textile_website_order_now",
        "cc_textile_tablet_inventory_transfer",
    ],
    "data": [
        "views/tablet_sales_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cc_textile_tablet_sales/static/src/js/tablet_sales_action.js",
            "cc_textile_tablet_sales/static/src/xml/tablet_sales_action.xml",
            "cc_textile_tablet_sales/static/src/scss/tablet_sales.scss",
        ],
    },
    "installable": True,
    "application": False,
}
