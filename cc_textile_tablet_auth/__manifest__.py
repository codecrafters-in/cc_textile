{
    "name": "CC Textile Tablet Auth",
    "summary": "Phone + WhatsApp OTP login for the Fabtoryx tablet app (issues an Odoo API key)",
    "description": """
Lets a staff member sign in to the Fabtoryx mobile/tablet app with their
email + Odoo password, or their mobile number + a WhatsApp OTP, instead of
pasting an API key. On a successful
verification the server mints a personal Odoo API key for that internal user and
returns it to the app, which stores it in the device keychain and uses it as the
Bearer token for the /json/2 external API.

Reuses the OTP plumbing from cc_textile_whatsapp_login (code/token hashing, the
Interakt send engine, cooldowns) but resolves an *internal* user (the customer
login flow deliberately rejects staff). Public, stateless endpoints:

  * POST /cc_textile/tablet/password/login {db?, login, password} -> {ok, api_key, db, ...}
  * POST /cc_textile/tablet/otp/send       {db?, phone}           -> {ok, token, masked}
  * POST /cc_textile/tablet/otp/verify     {db?, token, code}     -> {ok, api_key, db, ...}

``db`` is optional: when omitted the server uses the database Odoo resolves for
the host (single database or ``dbfilter``). Accounts with two-factor auth enabled
cannot use the password endpoint.

Prerequisites: WhatsApp/Interakt configured with an "otp" report. For local
development without Interakt, set the config parameter
``cc_textile_tablet_auth.dev_fixed_code`` (e.g. 123456) to skip the WhatsApp
send and accept that code.
""",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_tablet_sales",
        "cc_textile_whatsapp_login",
    ],
    "data": [],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
