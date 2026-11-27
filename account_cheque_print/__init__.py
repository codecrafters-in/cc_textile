from . import models
from . import report

CHEQUE_LAYOUT = 'account_cheque_print.action_report_cheque'


def _post_init_set_default_layout(env):
    """Use the configurable cheque layout for companies without a layout,
    and give every company a ready-to-calibrate starting format."""
    companies = env['res.company'].search([])
    companies.filtered(
        lambda c: not c.account_check_printing_layout
        or c.account_check_printing_layout == 'disabled'
    ).write({'account_check_printing_layout': CHEQUE_LAYOUT})
    Format = env['cheque.format']
    for company in companies:
        if not Format.search_count([('company_id', '=', company.id)]):
            Format.create({
                'name': 'Standard CTS-2010 Cheque (203 x 93 mm)',
                'company_id': company.id,
            })
