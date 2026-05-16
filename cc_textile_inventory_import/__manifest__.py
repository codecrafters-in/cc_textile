{
    "name": "CC Textile Inventory Import",
    "summary": "Import textile products, variants, barcodes, and stock from a single CSV",
    "version": "19.0.1.0.0",
    "category": "Inventory/Inventory",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "icon": "/cc_textile_inventory_import/static/description/icon.svg",
    "depends": [
        "account",
        "stock",
        "website_sale_stock",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/inventory_import_views.xml",
    ],
    "installable": True,
    "application": False,
}
