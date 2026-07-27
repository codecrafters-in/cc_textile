{
    "name": "CC Textile Customer Approval",
    "summary": "B2B customer details and approval gate for website shop access",
    "version": "19.0.1.3.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "icon": "/cc_textile_customer_approval/static/description/icon.svg",
    "depends": ["website_sale", "auth_signup", "portal", "mail", "contacts", "product", "cc_textile_whatsapp"],
    "data": [
        "security/ir.model.access.csv",
        "data/customer_type_data.xml",
        "data/mail_template_data.xml",
        "views/customer_type_views.xml",
        "views/res_config_settings_views.xml",
        "views/reject_wizard_views.xml",
        "views/res_partner_views.xml",
        "views/website_templates.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "cc_textile_customer_approval/static/src/js/b2b_form.js",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
