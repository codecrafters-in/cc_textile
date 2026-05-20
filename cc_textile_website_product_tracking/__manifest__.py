{
    "name": "CC Textile Website Product Tracking",
    "summary": "Product visit reporting based on standard website tracking",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "icon": "/cc_textile_website_product_tracking/static/description/icon.svg",
    "depends": [
        "website_sale",
    ],
    "data": [
        "views/website_track_views.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "cc_textile_website_product_tracking/static/src/interactions/product_time_spent.js",
        ],
    },
    "installable": True,
    "application": False,
}
