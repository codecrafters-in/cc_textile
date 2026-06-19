{
    "name": "CC Textile User Presence",
    "summary": "See which users and contacts are logged in right now",
    "description": """
Show a live login status (Online / Offline) and "Last Seen" time on the Users
and Contacts views, plus an "Online Now" filter, so the owner can see at a
glance who is currently logged in.

Because Odoo's native websocket presence only runs in the backend web client,
website/portal customers are kept fresh with a lightweight frontend heartbeat,
so B2B customers browsing the shop also show up as online.
""",
    "version": "19.0.1.0.0",
    "category": "Tools",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": ["mail", "contacts", "website"],
    "data": [
        "views/res_users_views.xml",
        "views/res_partner_views.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "cc_textile_user_presence/static/src/interactions/presence_heartbeat.js",
        ],
    },
    "installable": True,
    "application": False,
}
