{
    "name": "CC Textile Tablet Internal Transfer",
    "summary": "Tablet-friendly internal stock transfers between warehouses",
    "version": "19.0.1.0.0",
    "category": "Inventory/Inventory",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "stock",
        "web",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/tablet_internal_transfer_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cc_textile_tablet_internal_transfer/static/src/js/tablet_internal_transfer_action.js",
            "cc_textile_tablet_internal_transfer/static/src/xml/tablet_internal_transfer_action.xml",
            "cc_textile_tablet_internal_transfer/static/src/scss/tablet_internal_transfer.scss",
        ],
    },
    "application": False,
    "installable": True,
}
