{
    "name": "CC Textile Tablet Customer Access",
    "summary": "Create customer website logins and grant trial shop access from the mobile app",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "description": """
Puts the two ways a salesperson opens the shop for a new customer on the phone:

* **Create login** -- a portal account the customer signs into with a WhatsApp
  code on their own number, the same account the website signup would have made.
* **Grant trial access** -- the time-boxed, browse-only preview from
  ``cc_textile_trial_access``, with the login created alongside it so there is
  actually a way in.

Everything is exposed as ``cc_textile_tablet_*`` RPC methods on ``sale.order``,
matching the rest of the tablet API.
""",
    "depends": [
        "cc_textile_tablet_sales",
        "cc_textile_trial_access",
        "cc_textile_whatsapp_login",
    ],
    "data": [],
    "installable": True,
    "application": False,
}
