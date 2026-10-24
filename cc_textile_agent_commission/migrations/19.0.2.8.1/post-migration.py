from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})

    # Invoice lines typed in by hand without a product now earn commission:
    # create the lines missing on invoices already posted.
    env["cc.textile.agent.commission.line"].action_refresh_commission_lines()
