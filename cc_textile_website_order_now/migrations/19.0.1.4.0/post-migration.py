from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    """Release reservation pickings orphaned by past sale-line deletions.

    Deleting every line of a draft order nulled the moves' sale_line_id, which
    detached the picking from the order (sale_id -> False) while leaving it in
    ready state holding stock. Find those strays — outgoing, not done, no order
    link, origin still matching an existing sale order, and no move linked to
    any sale line — and cancel them so the reservations are released.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    candidates = env["stock.picking"].sudo().search([
        ("sale_id", "=", False),
        ("picking_type_code", "=", "outgoing"),
        ("state", "not in", ("done", "cancel")),
        ("origin", "!=", False),
    ])
    if not candidates:
        return
    order_names = set(
        env["sale.order"].sudo().search([
            ("name", "in", list(set(candidates.mapped("origin")))),
        ]).mapped("name")
    )
    stale = candidates.filtered(
        lambda picking: picking.origin in order_names
        and not picking.move_ids.sale_line_id
    )
    if stale:
        stale.action_cancel()
