{
    "name": "CodeCrafters Textile Agent Commissions",
    "summary": "Track non-accounting agent commissions and batch payouts for textile sales.",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "author": "CodeCrafters",
    "license": "LGPL-3",
    "depends": [
        "sale_stock",
        "account",
        "cc_textile_customer_approval",
        "cc_textile_small_bills",
    ],
    "data": [
        "security/agent_commission_groups.xml",
        "security/ir.model.access.csv",
        "data/ir_sequence_data.xml",
        "views/agent_commission_views.xml",
        "views/res_partner_views.xml",
        "wizard/agent_commission_payment_wizard_views.xml",
    ],
    "application": False,
    "installable": True,
}
