{
    "name": "CC Textile Invoice Auto Delivery",
    "summary": "Validate the sale order's deliveries automatically when the customer "
    "invoice is confirmed. Quantities are forced to the full demand (stock may go "
    "negative); if the delivery cannot be validated, the invoice posting is blocked. "
    "The LR No is optional: confirmed invoices without it are flagged LR Missing.",
    "version": "19.0.2.1.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "sale_stock",
        "account",
    ],
    "data": [
        "views/account_move_views.xml",
    ],
    "installable": True,
    "application": False,
}
