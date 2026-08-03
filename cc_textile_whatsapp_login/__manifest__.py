{
    "name": "CC Textile WhatsApp Login",
    "summary": "Customer WhatsApp OTP login through Interakt",
    "version": "19.0.1.1.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_customer_approval",
        "cc_textile_whatsapp",
        "phone_validation",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/res_config_settings_views.xml",
        "views/login_templates.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
