from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})

    # Commission is now earned only on fully settled bills, and each line shows the
    # Discount / Kasar given. Re-syncing fills the new discount ratios.
    env["cc.textile.agent.commission.line"].action_refresh_commission_lines()

    # Recompute the stored amounts for lines the resync left alone.
    lines = env["cc.textile.agent.commission.line"].search([])
    for name in ("commission_amount", "commission_payable", "base_amount_received", "discount_amount", "discount_percent"):
        env.add_to_compute(lines._fields[name], lines)
    lines.flush_recordset()
