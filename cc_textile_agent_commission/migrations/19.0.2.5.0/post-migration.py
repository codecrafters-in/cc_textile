from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})

    # A cash bill linked to an invoice used to be folded into the invoice's
    # commission line. It now has its own lines, settled and paid on its own:
    # re-syncing shrinks the invoice lines to the invoice part and creates the
    # cash-bill lines.
    env["cc.textile.agent.commission.line"].action_refresh_commission_lines()
