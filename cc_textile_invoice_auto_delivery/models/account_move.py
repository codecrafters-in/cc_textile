from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        posted._cc_textile_auto_validate_linked_deliveries()
        return posted

    def _cc_textile_auto_validate_linked_deliveries(self):
        """Validate the outgoing deliveries of the invoiced sale orders.

        Runs in the posting transaction on purpose: if a delivery cannot be
        validated (e.g. the order still awaits approval), the error propagates
        and the invoice posting is rolled back.
        """
        for move in self:
            if move.move_type != "out_invoice" or move.state != "posted":
                continue
            sale_lines = move.line_ids.sale_line_ids
            if not sale_lines or all(line.is_downpayment for line in sale_lines):
                continue
            orders = sale_lines.order_id
            pickings = orders.picking_ids.filtered(
                lambda picking: picking.picking_type_code == "outgoing"
                and picking.state not in ("done", "cancel")
            )
            if not pickings:
                continue
            to_assign = pickings.filtered(
                lambda picking: picking.state in ("confirmed", "waiting")
            )
            if to_assign:
                to_assign.action_assign()
            for stock_move in pickings.move_ids:
                if stock_move.state in ("done", "cancel"):
                    continue
                # Deliver the full demand even when (partially) unreserved:
                # over-ordering is allowed upstream, so stock may go negative.
                stock_move.quantity = stock_move.product_uom_qty
                stock_move.picked = True
            pickings.with_context(
                skip_backorder=True,
                picking_ids_not_to_backorder=pickings.ids,
            ).button_validate()
