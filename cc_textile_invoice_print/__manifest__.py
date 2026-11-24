{
    "name": "CC Textile Invoice & CH Print",
    "summary": "Indian textile tax-invoice print (replaces the standard invoice) and a "
    "group-gated CH 'Order Form / Estimate' print for the linked small bills.",
    "version": "19.0.1.5.0",
    "category": "Accounting/Accounting",
    "author": "CodeCrafters",
    "license": "LGPL-3",
    "depends": [
        "account",
        "l10n_in",
        "cc_textile_small_bills",
        "cc_textile_invoice_auto_delivery",
        "cc_textile_agent_commission",
        "cc_textile_set_builder",
    ],
    "data": [
        "report/paperformat.xml",
        "report/textile_tax_invoice_report.xml",
        "report/ch_order_form_report.xml",
        "report/textile_sale_delivery_report.xml",
        "report/invoice_action_override.xml",
        "views/account_move_views.xml",
        "views/small_invoice_views.xml",
    ],
    "installable": True,
    "application": False,
}
