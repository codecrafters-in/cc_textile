{
    "name": "CC Textile Website Agent",
    "summary": "Allow agents to browse the website shop with prices hidden.",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "depends": [
        "website_sale",
        "cc_textile_agent_commission",
        "cc_textile_customer_approval",
    ],
    "data": [
        "views/res_partner_views.xml",
        "views/website_sale_agent_templates.xml",
    ],
    "installable": True,
    "application": False,
}
