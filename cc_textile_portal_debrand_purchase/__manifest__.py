{
    "name": "CC Textile Portal Debranding (Purchase)",
    "summary": "Removes the 'Connect with your software' EDI promo from the purchase portal and reports",
    "description": """
Auto-installing bridge: applies the CC Textile portal debranding to the
Purchase app's portal and reports. It depends on `purchase`, so it only
installs automatically when Purchase is already present and never forces
Purchase to be installed.
    """,
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": ["cc_textile_portal_debrand", "purchase"],
    "data": [
        "views/purchase_debrand.xml",
    ],
    "auto_install": True,
    "installable": True,
    "application": False,
}
