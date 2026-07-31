{
    "name": "CC Textile Website Watermark",
    "summary": "Logged-in shop access with dynamic customer watermarks on product images",
    "version": "19.0.1.2.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "icon": "/cc_textile_website_watermark/static/description/icon.svg",
    "depends": ["website_sale"],
    "data": [
        "views/res_config_settings_views.xml",
        "views/product_image_views.xml",
        "views/website_sale_templates.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "cc_textile_website_watermark/static/src/js/download_friction.js",
            "cc_textile_website_watermark/static/src/scss/download_friction.scss",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
