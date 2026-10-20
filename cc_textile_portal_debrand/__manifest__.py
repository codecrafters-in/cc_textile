{
    "name": "CC Textile Portal Debranding",
    "summary": "Remove the 'Connect with your software' EDI promo from the sale order portal (Odoo removed it from the PDF report itself)",
    "version": "19.0.1.2.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": ["sale", "portal"],
    "data": [
        "views/portal_templates.xml",
    ],
    "installable": True,
    "application": False,
}
