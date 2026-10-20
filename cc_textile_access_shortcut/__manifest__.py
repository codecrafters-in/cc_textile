{
    "name": "CC Textile Access Shortcut",
    "summary": "Keyboard shortcut that turns off Small Bills, Agent Commissions, Purchase Small Bills and CH Books for all users",
    "description": """
Press Ctrl+Alt+Shift+H (Mac: Cmd+Ctrl+Shift+H) on any backend page to set,
for every user:

* Sales > Small Bills Register = No
* Sales > Agent Commissions = No
* Supply Chain > Purchase Small Bills Register = No
* Accounting > CH Books (Kachha) = No (when CH Books is installed)

Every open Odoo backend page then reloads, so the menus and buttons disappear
from all screens straight away.

Any internal user can use the shortcut. It only turns access off: an
administrator gives it back per user in Settings > Users.
""",
    "version": "19.0.1.0.0",
    "category": "Tools",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "bus",
        "cc_textile_small_bills",
        "cc_textile_agent_commission",
        "cc_textile_purchase_small_bills",
    ],
    "assets": {
        "web.assets_backend": [
            "cc_textile_access_shortcut/static/src/access_shortcut_service.js",
        ],
    },
    "installable": True,
    "application": False,
}
