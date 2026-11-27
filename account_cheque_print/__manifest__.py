{
    'name': 'Cheque Printing (Configurable Layouts)',
    'version': '19.0.1.0.0',
    'category': 'Accounting/Accounting',
    'summary': 'Print payments on any pre-printed bank cheque with '
               'millimetre-precise, configurable layouts',
    'description': """
Configurable Cheque Printing
============================
* Define one or more cheque formats (one per bank / cheque leaf design).
* Position every element (date, payee, amount in words, amount in figures,
  A/C Payee crossing, cheque number, memo, company signature line) in mm.
* Boxed date printing (e.g. DDMMYYYY for CTS-2010 cheques).
* Indian (lakh / crore) or international number grouping and words.
* Test print with sample data, a mm grid and an optional scan of a blank
  cheque as background to calibrate the layout quickly.
* Plugs into Odoo's standard "Print Check" flow of account_check_printing:
  check numbering, "Checks to Print" filter, sent status, void, etc.
""",
    'author': 'CodeCrafters',
    'depends': ['account_check_printing'],
    'external_dependencies': {'python': ['num2words']},
    'data': [
        'security/ir.model.access.csv',
        'security/cheque_format_security.xml',
        'report/cheque_report.xml',
        'report/cheque_templates.xml',
        'views/cheque_format_views.xml',
        'views/account_journal_views.xml',
    ],
    'post_init_hook': '_post_init_set_default_layout',
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
