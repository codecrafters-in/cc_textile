{
    "name": "CC Textile Single Session",
    "summary": "Allow each user only one active login; a new login logs out the other devices",
    "description": """
When a user logs in on a new device or browser, every other session of that
user is ended, so an account can only be used in one place at a time. Applies
to internal users and portal/website customers alike, and to every interactive
login method (password, WhatsApp OTP, passkey, two-factor).

How it works:

* A random per-user session key is part of Odoo's session token. Each login
  generates a new key, so every older session token stops matching and Odoo
  logs that session out on its next request (browser, RPC or websocket).
* The other sessions are also revoked like "Log out" in the user's Devices
  list, so that list stays accurate.
* Open pages check every 30 seconds (and when the tab becomes visible again)
  and reload as soon as their session has ended, so the old device lands on
  the login page without the user clicking anything.

Not affected: API-key access (the tablet app, /json/2, XML-RPC). Those do not
use browser sessions.
""",
    "version": "19.0.1.0.0",
    "category": "Tools",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": ["web", "auth_totp"],
    "assets": {
        "web.assets_backend": [
            "cc_textile_single_session/static/src/single_session_service.js",
        ],
        "web.assets_frontend": [
            "cc_textile_single_session/static/src/single_session_service.js",
        ],
    },
    "installable": True,
    "application": False,
}
