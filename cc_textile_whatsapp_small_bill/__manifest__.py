{
    "name": "CC Textile Small Bill Statement WhatsApp",
    "summary": "Send the small bill statement to customers on WhatsApp.",
    "description": "Bridge module that adds a WhatsApp channel to the small bill "
    "statement wizard: it renders the statement PDF and sends it through the "
    "cc_textile_whatsapp (Interakt) engine alongside the email option.",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_small_bills",
        "cc_textile_whatsapp",
        "cc_textile_agent_commission",
    ],
    "data": [
        "data/cc_wp_reports_data.xml",
        "data/cron.xml",
        "views/res_config_settings_views.xml",
        "wizard/small_bill_statement_wizard_views.xml",
    ],
    "installable": True,
    "application": False,
}
