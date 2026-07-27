{
    "name": "CC Textile Central Stock",
    "summary": "Branch sale orders reserve and deliver from the parent company's "
    "central warehouse while invoicing in their own branch company.",
    "version": "19.0.1.1.1",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_website_order_now",
        "cc_textile_invoice_auto_delivery",
        "sale_stock",
    ],
    "data": [
        "views/res_config_settings_views.xml",
        "views/sale_order_views.xml",
    ],
    "installable": True,
    "application": False,
}
