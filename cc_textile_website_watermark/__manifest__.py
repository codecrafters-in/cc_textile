{
    "name": "CC Textile Website Watermark",
    "summary": "Logged-in shop access with dynamic customer watermarks on product images",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": ["website_sale"],
    "data": [
        "views/res_config_settings_views.xml",
        "views/product_image_views.xml",
        "views/website_sale_templates.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
