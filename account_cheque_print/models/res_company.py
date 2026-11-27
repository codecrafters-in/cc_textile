from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    # The key must be the full xmlid of the report action (see account_check_printing).
    account_check_printing_layout = fields.Selection(
        selection_add=[('account_cheque_print.action_report_cheque', 'Configurable Cheque Format')],
        ondelete={'account_cheque_print.action_report_cheque': 'set default'},
    )
