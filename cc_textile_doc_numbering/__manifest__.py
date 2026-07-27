{
    "name": "CodeCrafters Textile Document Numbering",
    "summary": "Give every company and branch its own numbering series for orders, invoices, bills and CH documents.",
    "description": """
Per-Company Document Numbering
==============================

Branch companies share their parent's chart of accounts, and therefore its
journals.  Out of the box that means every branch draws invoice numbers from the
*same* series as the parent, and sales / purchase orders share a single global
sequence too.

This module gives each company its own clearly labelled series::

    Aura            A/SO/0001    A/INV/0001    A/SBI/0001    A/PSB/0001
    Aura Creation   ACR/SO/0001  ACR/INV/0001  ACR/SBI/0001  ACR/PSB/0001
    Aura Beautiq    ABQ/SO/0001  ABQ/INV/0001  ABQ/SBI/0001  ABQ/PSB/0001

Set a short code on each company, press *Set Up Numbering*, and every document
type is configured in one go.  Each prefix stays editable afterwards.

Everything is opt-in: a company or document type with no configuration row keeps
Odoo's standard numbering, untouched.
""",
    "version": "19.0.1.0.0",
    "category": "Accounting/Accounting",
    "author": "CodeCrafters",
    "license": "LGPL-3",
    "depends": [
        "account",
        "sale",
        "purchase",
        "stock",
    ],
    "data": [
        "security/ir.model.access.csv",
        "security/cc_doc_sequence_rules.xml",
        "views/cc_doc_sequence_views.xml",
        "views/res_company_views.xml",
        "wizard/cc_doc_numbering_setup_views.xml",
    ],
    "application": False,
    "installable": True,
}
