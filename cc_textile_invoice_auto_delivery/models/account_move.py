from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    cc_textile_transport_partner_name = fields.Char(
        string="Transport Partner Name",
        copy=False,
    )
    cc_textile_lr_no = fields.Char(string="LR No", copy=False)
    cc_textile_package_count = fields.Integer(string="No of Packages", copy=False)
    cc_textile_total_set = fields.Integer(string="Total Set", copy=False)
    cc_textile_lr_missing = fields.Boolean(
        string="LR Missing",
        compute="_compute_cc_textile_lr_missing",
        store=True,
        help="Confirmed customer invoice that dispatched goods (sale order with "
        "a delivery) but has no LR No yet. Add it in the Delivery Details tab "
        "or ask the transporter for it.",
    )

    cc_textile_lr_display = fields.Char(
        string="LR No (list)",
        compute="_compute_cc_textile_lr_display",
    )

    @api.depends("cc_textile_lr_no", "cc_textile_lr_missing")
    def _compute_cc_textile_lr_display(self):
        for move in self:
            if move.cc_textile_lr_missing:
                move.cc_textile_lr_display = self.env._("LR Missing")
            else:
                move.cc_textile_lr_display = move.cc_textile_lr_no or False

    @api.depends(
        "move_type",
        "state",
        "cc_textile_lr_no",
        "line_ids.sale_line_ids.is_downpayment",
        "line_ids.sale_line_ids.order_id.picking_ids",
    )
    def _compute_cc_textile_lr_missing(self):
        for move in self:
            move.cc_textile_lr_missing = (
                move.move_type == "out_invoice"
                and move.state == "posted"
                and not (move.cc_textile_lr_no or "").strip()
                and move._cc_textile_has_dispatch()
            )

    def _cc_textile_has_dispatch(self):
        """True when the invoice is for goods of a sale order with a delivery
        (not a pure down payment)."""
        self.ensure_one()
        sale_lines = self.line_ids.sale_line_ids.filtered(lambda line: not line.is_downpayment)
        return any(
            picking.picking_type_code == "outgoing" and picking.state != "cancel"
            for picking in sale_lines.order_id.picking_ids
        )

    def _post(self, soft=True):
        # The LR No is optional: invoices without it are flagged "LR Missing"
        # (list badge, filter, form banner) so it can be added later.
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
