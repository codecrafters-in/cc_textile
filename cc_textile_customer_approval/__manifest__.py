{
    "name": "CC Textile Customer Approval",
    "summary": "B2B customer details and approval gate for website shop access",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": ["website_sale", "auth_signup", "portal", "mail"],
    "data": [
        "data/mail_template_data.xml",
        "views/res_config_settings_views.xml",
        "views/res_partner_views.xml",
        "views/website_templates.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
