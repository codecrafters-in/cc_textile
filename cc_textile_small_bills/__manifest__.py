{
    "name": "CodeCrafters Textile Small Bills",
    "summary": "Track small-bill portions of sale orders with inventory and payment visibility.",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "author": "CodeCrafters",
    "license": "LGPL-3",
    "depends": [
        "sale_stock",
        "account",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/small_bill_sequence.xml",
        "views/res_config_settings_views.xml",
        "views/small_bill_views.xml",
        "views/sale_order_views.xml",
        "views/account_move_views.xml",
        "wizard/small_bill_split_wizard_views.xml",
        "wizard/small_bill_cancel_wizard_views.xml",
    ],
    "application": False,
    "installable": True,
}
