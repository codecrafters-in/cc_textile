from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})

    # 1. Lines used to link to their payout directly (payout_id, dropped from the
    # model but still present as a DB column); convert each link into a payout
    # allocation at the full commission amount — the old lifecycle only put
    # fully-paid invoices into payouts.
    cr.execute(
        """
        INSERT INTO cc_textile_agent_commission_payout_line
               (payout_id, commission_line_id, amount,
                create_uid, create_date, write_uid, write_date)
        SELECT line.payout_id, line.id, line.commission_amount,
               1, now() at time zone 'UTC', 1, now() at time zone 'UTC'
          FROM cc_textile_agent_commission_line line
         WHERE line.payout_id IS NOT NULL
           AND NOT EXISTS (
               SELECT 1
                 FROM cc_textile_agent_commission_payout_line existing
                WHERE existing.payout_id = line.payout_id
                  AND existing.commission_line_id = line.id
           )
        """
    )

    # 2. Pre-existing lines were only ever created for fully-paid invoices.
    cr.execute(
        """
        UPDATE cc_textile_agent_commission_line
           SET invoice_paid_ratio = 1.0,
               small_paid_ratio = 1.0,
               payment_completed = TRUE
        """
    )

    # Materialize the new stored computes (payable, allocation-based reporting
    # amounts, payout status, related fields on the allocation rows).
    lines = env["cc.textile.agent.commission.line"].search([])
    env.add_to_compute(lines._fields["commission_payable"], lines)
    env.add_to_compute(lines._fields["amount_allocated"], lines)
    env.add_to_compute(lines._fields["amount_paid"], lines)
    env.add_to_compute(lines._fields["amount_pending"], lines)
    env.add_to_compute(lines._fields["amount_in_payout"], lines)
    env.add_to_compute(lines._fields["amount_payable_remaining"], lines)
    env.add_to_compute(lines._fields["payout_status"], lines)
    env.add_to_compute(lines._fields["invoice_date_due"], lines)
    allocations = env["cc.textile.agent.commission.payout.line"].search([])
    for field_name in ("payout_state", "agent_id", "company_id", "date"):
        env.add_to_compute(allocations._fields[field_name], allocations)
    lines.flush_recordset()
    allocations.flush_recordset()

    # 3. Full resync: creates the newly-expected lines for posted but unpaid or
    # partially paid historical invoices, rebuilds payment snapshots, and
    # replaces step 2's approximation with exact ratios from real residuals.
    env["cc.textile.agent.commission.line"].action_refresh_commission_lines()

    # 4. Payout totals now come from allocations.
    payouts = env["cc.textile.agent.commission.payout"].search([])
    env.add_to_compute(payouts._fields["total_amount"], payouts)
    env.add_to_compute(payouts._fields["balance_amount"], payouts)
    payouts.flush_recordset()
