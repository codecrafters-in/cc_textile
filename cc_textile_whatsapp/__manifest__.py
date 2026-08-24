{
    "name": "CC Textile WhatsApp",
    "summary": "WhatsApp engine for Odoo through Interakt: templates, chatter, messaging",
    "description": "Reusable WhatsApp engine on the Interakt API: account config, "
    "template registry (cc.wp.reports), message log with delivery states, and a "
    "WhatsApp button in the chatter. Any module can send messages through it.",
    "version": "19.0.1.0.2",
    "category": "Marketing/WhatsApp",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "mail",
        "phone_validation",
    ],
    "data": [
        "security/res_groups.xml",
        "security/ir.model.access.csv",
        "data/cc_wp_reports_data.xml",
        "views/whatsapp_account_views.xml",
        "views/cc_wp_reports_views.xml",
        "views/whatsapp_message_views.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cc_textile_whatsapp/static/src/chatter/*.js",
            "cc_textile_whatsapp/static/src/chatter/*.xml",
        ],
    },
    "installable": True,
    "application": True,
}
