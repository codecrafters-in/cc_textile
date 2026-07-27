from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})

    # Commission used to be released on the *settled* amount, so a bill closed with
    # a Discount / Kasar, a payment write-off, a credit note or a cash-bill
    # deduction paid commission on money that never came in. Re-syncing recomputes
    # every ratio from the cash actually received (and off the untaxed base).
    env["cc.textile.agent.commission.line"].action_refresh_commission_lines()

    # Materialize the new stored "Received Base" for lines the resync left alone.
    lines = env["cc.textile.agent.commission.line"].search([])
    env.add_to_compute(lines._fields["base_amount_received"], lines)
    lines.flush_recordset()
