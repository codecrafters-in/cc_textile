{
    "name": "CC Textile Website Transport Partner",
    "summary": "Collect the customer's transport partner name during website checkout "
    "and flow it partner -> sale order -> invoice, with write-back on edits.",
    "version": "19.0.2.0.1",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_website_order_now",
        "cc_textile_invoice_auto_delivery",
    ],
    "data": [
        "views/res_partner_views.xml",
        "views/sale_order_views.xml",
        "views/website_sale_templates.xml",
    ],
    "installable": True,
    "application": False,
}
