from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})

    # A credit note now takes only its untaxed part off the commission base (it
    # also reverses its tax), and lines show the money received with tax.
    env["cc.textile.agent.commission.line"].action_refresh_commission_lines()
    lines = env["cc.textile.agent.commission.line"].search([])
    env.add_to_compute(lines._fields["amount_received"], lines)
    lines.flush_recordset()
