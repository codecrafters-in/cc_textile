{
    "name": "CC Textile License Guard",
    "summary": "Expiry and internal user limits for textile deployments",
    "version": "19.0.1.0.0",
    "category": "Technical",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "icon": "/cc_textile_license_guard/static/description/icon.svg",
    "depends": ["base", "web"],
    "data": [
        "views/license_expired_templates.xml",
        "views/license_guard_settings_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "cc_textile_license_guard/static/src/license_warning/license_warning.js",
            "cc_textile_license_guard/static/src/license_warning/license_warning.xml",
            "cc_textile_license_guard/static/src/license_warning/license_warning.scss",
        ],
    },
    "installable": True,
    "application": False,
}
