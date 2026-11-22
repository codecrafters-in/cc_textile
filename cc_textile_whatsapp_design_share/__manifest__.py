{
    "name": "CC Textile WhatsApp Design Share",
    "summary": "Share textile bundles/sets on WhatsApp with a per-customer watermark",
    "description": "Select bundles, pick customers and send each customer the "
    "product photo watermarked with their own ID, plus design number, sizes "
    "and price, through the Interakt engine of cc_textile_whatsapp.",
    "version": "19.0.1.1.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "icon": "/cc_textile_whatsapp_design_share/static/description/icon.svg",
    "depends": [
        "sales_team",
        "cc_textile_whatsapp",
        "cc_textile_set_builder",
        "cc_textile_website_watermark",
    ],
    "data": [
        "security/ir.model.access.csv",
        "data/cc_wp_reports_data.xml",
        "wizard/design_share_wizard_views.xml",
        "views/cc_textile_bundle_views.xml",
    ],
    "assets": {
        "web.assets_tests": [
            "cc_textile_whatsapp_design_share/static/tests/tours/*.js",
        ],
    },
    "installable": True,
    "application": False,
}
