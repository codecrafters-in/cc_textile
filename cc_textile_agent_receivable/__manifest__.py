{
    "name": "CC Textile CH Receivable by Agent",
    "summary": "CH Receivable (invoices + small bills, aged) grouped by agent, then customer and bill.",
    "description": "Adds a separate 'CH Receivable by Agent' report under Sales > CH Reports. It reuses "
    "the CH Receivable figures and ageing unchanged and only adds an Agent level on top "
    "(the customer's agent; customers without one under 'No agent'). The original CH "
    "Receivable report is not modified, so this module can be uninstalled at any time.",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "license": "LGPL-3",
    "depends": [
        "cc_textile_small_bills",
        "cc_textile_agent_commission",
    ],
    "data": [
        "data/agent_receivable_report.xml",
    ],
    "installable": True,
    "application": False,
}
