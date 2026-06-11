from odoo import _, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    cc_textile_transport_mode_id = fields.Many2one(
        "cc.textile.transport.mode",
        string="Transport Mode",
        copy=False,
    )
    cc_textile_lr_no = fields.Char(string="LR No", copy=False)
    cc_textile_package_count = fields.Integer(string="No of Packages", copy=False)
    cc_textile_total_set = fields.Integer(string="Total Set", copy=False)

    def _post(self, soft=True):
        self._cc_textile_check_lr_no()
        posted = super()._post(soft=soft)
        posted._cc_textile_auto_validate_linked_deliveries()
        return posted

    def _cc_textile_deliveries_to_validate(self):
        """Outgoing deliveries of the invoiced sale orders still to validate.

        Empty for anything that is not a customer invoice, for invoices
        without a sale order link, for pure down-payment invoices and when
        every delivery is already done/cancelled.
        """
        self.ensure_one()
        if self.move_type != "out_invoice":
            return self.env["stock.picking"]
        sale_lines = self.line_ids.sale_line_ids
        if not sale_lines or all(line.is_downpayment for line in sale_lines):
            return self.env["stock.picking"]
        return sale_lines.order_id.picking_ids.filtered(
            lambda picking: picking.picking_type_code == "outgoing"
            and picking.state not in ("done", "cancel")
        )

    def _cc_textile_check_lr_no(self):
        """Confirming the invoice validates its delivery, so require the LR No
        (proof of dispatch) whenever there is still a delivery to validate."""
        for move in self:
            if move.cc_textile_lr_no or move.state == "posted":
                continue
            if move._cc_textile_deliveries_to_validate():
                raise UserError(_(
                    "Set the LR No in the Delivery Details tab of %(invoice)s "
                    "before confirming: confirming this invoice validates its "
                    "delivery, so the LR No is required as proof of dispatch.",
                    invoice=move.display_name,
                ))

    def _cc_textile_auto_validate_linked_deliveries(self):
        """Validate the outgoing deliveries of the invoiced sale orders.

        Runs in the posting transaction on purpose: if a delivery cannot be
        validated (e.g. the order still awaits approval), the error propagates
        and the invoice posting is rolled back.
        """
        for move in self:
            if move.state != "posted":
                continue
            pickings = move._cc_textile_deliveries_to_validate()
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
