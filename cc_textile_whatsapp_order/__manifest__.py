{
    "name": "CC Textile Website Order WhatsApp",
    "summary": "WhatsApp notifications for website orders: pending, approved, "
    "rejected, and an invoice dispatch button with merged PDF attachments.",
    "description": "Bridge module that sends Interakt WhatsApp messages through "
    "the cc_textile_whatsapp engine at each step of the website Order Now flow "
    "(pending approval, approved, rejected) and adds a 'Send on WhatsApp' button "
    "on the customer invoice that merges the invoice with the LR/dispatch "
    "documents into a single PDF.",
    "version": "19.0.1.1.0",
    "category": "Sales/Sales",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_whatsapp",
        "cc_textile_website_order_now",
        "cc_textile_invoice_auto_delivery",
        "cc_textile_invoice_print",
    ],
    "data": [
        "data/cc_wp_reports_data.xml",
        "views/account_move_views.xml",
        "views/small_invoice_views.xml",
    ],
    "installable": True,
    "application": False,
}
