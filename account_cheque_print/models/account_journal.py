from odoo import fields, models


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    cheque_format_id = fields.Many2one(
        'cheque.format',
        string='Cheque Format',
        check_company=True,
        domain="[('company_id', '=', company_id)]",
        help="Cheque format used to print cheques from this journal when the "
             "'Configurable Cheque Format' layout is selected. If empty, the "
             "first cheque format of the company is used.",
    )
