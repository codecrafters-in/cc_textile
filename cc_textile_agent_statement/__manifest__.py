{
    "name": "CC Textile Agent Outstanding Statement",
    "summary": "Agent-wise PDF / Excel of pending invoices and small bills, with pending days, downloadable and sent on WhatsApp / email.",
    "description": "One statement per agent listing every customer of that agent with their "
    "unpaid invoices (WT) and/or small bills (CH): bill date, last payment date, total, "
    "received (payments plus discount / aadat / hamali), pending and days pending, "
    "optionally only bills pending N days or more; also exported to Excel. Only available to "
    "users with the Agent Commissions access right.",
    "version": "19.0.1.1.0",
    "category": "Sales/Sales",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "license": "LGPL-3",
    "depends": [
        "cc_textile_agent_commission",
        "cc_textile_small_bills",
        "cc_textile_whatsapp_small_bill",
    ],
    "data": [
        "security/ir.model.access.csv",
        "report/agent_statement_report.xml",
        "data/mail_template_agent_statement.xml",
        "wizard/agent_statement_wizard_views.xml",
        "views/cc_textile_agent_views.xml",
    ],
    "installable": True,
    "application": False,
}
