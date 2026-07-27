{
    "name": "CodeCrafters Textile Payment Discount",
    "summary": "Give (or take) a partner-visible discount / kasar while registering an invoice or vendor bill payment, in one step.",
    "description": """
Register Payment + Discount / Kasar
===================================

Adds a *Discount / Kasar* field directly inside the standard **Register Payment**
wizard for customer invoices.

When you settle an invoice for less than its full amount, enter the cash amount
you actually received plus the discount you are giving.  On confirm the module:

* books the discount as a **miscellaneous journal entry** (Dr Discount Allowed /
  Cr Debtors) with the customer set, so it appears as a clear discount line on
  the **Partner Ledger / Customer Statement**;
* reconciles that discount against the invoice; and
* registers the cash payment for the remaining amount.

One click, and the customer statement shows: Invoice, Discount, Payment, Balance 0.
Unlike a payment *write-off* (which posts to an income/expense account that never
shows on customer reports), the discount is visible to the customer.

The same field works on **vendor bills**: enter the kasar you are deducting and the
module books Dr Creditors / Cr Discount Received, so the vendor ledger shows
Bill, Discount, Payment, Balance 0.
""",
    "version": "19.0.2.0.0",
    "category": "Accounting/Accounting",
    "author": "CodeCrafters",
    "license": "LGPL-3",
    "depends": [
        "account",
    ],
    "data": [
        "views/res_config_settings_views.xml",
        "wizard/account_payment_register_views.xml",
    ],
    "post_init_hook": "post_init_hook",
    "application": False,
    "installable": True,
}
