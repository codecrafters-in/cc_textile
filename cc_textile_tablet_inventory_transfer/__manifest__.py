{
    "name": "CC Textile Tablet Inventory Transfer",
    "summary": "Tablet-friendly manual inward references for later office receipt processing",
    "version": "19.0.1.1.0",
    "category": "Inventory/Inventory",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "purchase_stock",
        "sale",
        "web",
        "mail",
    ],
    "data": [
        "security/manual_inward_security.xml",
        "security/ir.model.access.csv",
        "data/manual_inward_sequence.xml",
        "views/manual_inward_views.xml",
        "views/tablet_inventory_transfer_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cc_textile_tablet_inventory_transfer/static/src/js/tablet_inventory_transfer_action.js",
            "cc_textile_tablet_inventory_transfer/static/src/xml/tablet_inventory_transfer_action.xml",
            "cc_textile_tablet_inventory_transfer/static/src/scss/tablet_inventory_transfer.scss",
        ],
    },
    "application": False,
    "installable": True,
}
