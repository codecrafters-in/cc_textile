from odoo import api, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # ------------------------------------------------------------------
    # Central warehouse resolution / gating
    # ------------------------------------------------------------------
    def _cc_textile_central_stock_warehouse(self):
        """Return the single global parent-company central warehouse, or empty.

        Configured in Settings (Inventory) and stored as an
        ``ir.config_parameter``. Empty result => the feature is disabled.
        """
        param = self.env["ir.config_parameter"].sudo().get_param(
            "cc_textile_central_stock.central_warehouse_id"
        )
        if not param or not str(param).isdigit():
            return self.env["stock.warehouse"]
        return self.env["stock.warehouse"].sudo().browse(int(param)).exists()

    def _cc_textile_is_central_branch_order(self):
        """True when this backend order must be fulfilled from the central
        warehouse (a "branch" order: its company differs from the central
        company).

        Pure backend orders only: website and tablet orders carry a
        ``website_id`` and run their own Order-Now reservation/approval flow,
        so they are deliberately excluded here.
        """
        self.ensure_one()
        if self.website_id:
            return False
        if self.cc_textile_order_now_requires_approval:
            return False
        if not self.partner_shipping_id:
            return False
        central = self._cc_textile_central_stock_warehouse()
        if not central:
            return False
        return self.company_id != central.company_id

    # ------------------------------------------------------------------
    # Reserve-at-creation + live sync
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        if not self.env.context.get("cc_textile_syncing_central"):
            draft_orders = orders.filtered(lambda o: o.state in ("draft", "sent"))
            if draft_orders:
                draft_orders._cc_textile_sync_central_reservation()
        return orders

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get("cc_textile_syncing_central"):
            return res
        if "order_line" in vals or "company_id" in vals:
            draft_orders = self.filtered(lambda o: o.state in ("draft", "sent"))
            if draft_orders:
                draft_orders._cc_textile_sync_central_reservation()
        return res

    def _cc_textile_sync_central_reservation(self):
        """Keep the central reservation picking in step with the order lines.

        Creates the picking on first storable line, reconciles it on later
        edits, and tears it down when the order stops qualifying (e.g. the
        company is switched back to the central company).
        """
        for order in self:
            # Website / tablet Order-Now orders own their reservation through
            # their own flow and reuse the same stock fields, so this backend
            # feature must never create or tear down their pickings.
            if order.website_id or order.cc_textile_order_now_requires_approval:
                continue
            if not order._cc_textile_is_central_branch_order():
                order._cc_textile_teardown_central_reservation()
                continue
            central = order._cc_textile_central_stock_warehouse()
            if (
                order.cc_textile_order_now_stock_warehouse_id != central
                or order.cc_textile_order_now_stock_company_id != central.company_id
            ):
                order.with_context(cc_textile_syncing_central=True).write({
                    "cc_textile_order_now_stock_company_id": central.company_id.id,
                    "cc_textile_order_now_stock_warehouse_id": central.id,
                })
            picking = order.picking_ids.filtered(
                lambda p: p.picking_type_code == "outgoing"
                and p.company_id == central.company_id
                and p.state not in ("done", "cancel")
            )[:1]
            if not picking:
                # Reuse the website Order-Now primitive verbatim: it creates the
                # picking with_company(central).sudo(), confirms and assigns.
                order._cc_textile_create_order_now_stock_reservation()
            else:
                order._cc_textile_reconcile_central_picking(picking, central)

    def _cc_textile_teardown_central_reservation(self):
        """Cancel the central reservation and clear the stock fields.

        Used when a still-draft order no longer qualifies (company switched
        back to the central company, or the feature was disabled). Never
        touches a confirmed order's delivery.
        """
        for order in self:
            if order.state not in ("draft", "sent"):
                continue
            central_company = order.cc_textile_order_now_stock_company_id
            if central_company:
                pickings = order.picking_ids.filtered(
                    lambda p: p.picking_type_code == "outgoing"
                    and p.company_id == central_company
                    and p.state not in ("done", "cancel")
                )
                if pickings:
                    pickings.sudo().action_cancel()
            if (
                order.cc_textile_order_now_stock_warehouse_id
                or order.cc_textile_order_now_stock_company_id
            ):
                order.with_context(cc_textile_syncing_central=True).write({
                    "cc_textile_order_now_stock_warehouse_id": False,
                    "cc_textile_order_now_stock_company_id": False,
                })

    def _cc_textile_central_move_vals(self, line, warehouse):
        self.ensure_one()
        return {
            "description_picking": line.name,
            "product_id": line.product_id.id,
            "product_uom_qty": line.product_uom_qty,
            "product_uom": line.product_uom_id.id,
            "location_id": warehouse.lot_stock_id.id,
            "location_dest_id": self.partner_shipping_id.property_stock_customer.id,
            "company_id": warehouse.company_id.id,
            "picking_type_id": warehouse.out_type_id.id,
            "warehouse_id": warehouse.id,
            "sale_line_id": line.id,
            "origin": self.name,
            "partner_id": self.partner_shipping_id.id,
        }

    def _cc_textile_reconcile_central_picking(self, picking, warehouse):
        """Reconcile an existing (possibly already ``assigned``) central picking
        against the current order lines, keyed on ``sale_line_id``.

        Recipe: unreserve everything, mutate quantities / add / cancel moves,
        then re-assign once. Unreserving up front avoids the partial-reserve
        edge cases when a quantity shrinks below the reserved amount.
        """
        self.ensure_one()
        picking = picking.sudo().with_company(warehouse.company_id)
        lines = self._cc_textile_order_now_stock_lines()
        if not lines:
            # No storable line left -> nothing to deliver.
            picking.action_cancel()
            return
        lines_by_id = {line.id: line for line in lines}

        live_moves = picking.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        )
        if live_moves:
            live_moves._do_unreserve()

        seen_line_ids = set()
        moves_to_cancel = self.env["stock.move"].sudo()
        for move in live_moves:
            line = move.sale_line_id
            if line and line.id in lines_by_id:
                seen_line_ids.add(line.id)
                target_qty = lines_by_id[line.id].product_uom_qty
                if move.product_uom.compare(move.product_uom_qty, target_qty) != 0:
                    move.product_uom_qty = target_qty
            else:
                moves_to_cancel |= move

        if moves_to_cancel:
            moves_to_cancel._action_cancel()
            cancelled = moves_to_cancel.filtered(lambda m: m.state == "cancel")
            if cancelled:
                cancelled.unlink()

        new_vals = [
            (0, 0, self._cc_textile_central_move_vals(lines_by_id[line_id], warehouse))
            for line_id in lines_by_id
            if line_id not in seen_line_ids
        ]
        if new_vals:
            picking.write({"move_ids": new_vals})
            picking.action_confirm()

        remaining = picking.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        )
        if not remaining:
            picking.action_cancel()
            return
        picking.action_assign()

    # ------------------------------------------------------------------
    # Confirm: suppress the branch-warehouse procurement
    # ------------------------------------------------------------------
    def action_confirm(self):
        branch_orders = self.filtered(
            lambda o: o._cc_textile_is_central_branch_order()
        )
        draft_branch = branch_orders.filtered(lambda o: o.state in ("draft", "sent"))
        if draft_branch:
            # Make the central picking match the final line set before confirm.
            draft_branch._cc_textile_sync_central_reservation()
        other_orders = self - branch_orders
        res = True
        if branch_orders:
            # skip_procurement=True => sale_stock generates no branch delivery;
            # the manually-created central picking is the only outgoing transfer.
            res = super(
                SaleOrder,
                branch_orders.with_context(skip_procurement=True),
            ).action_confirm()
        if other_orders:
            res = super(SaleOrder, other_orders).action_confirm()
        return res


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get("cc_textile_syncing_central"):
            return res
        # Direct line edits (quantity / product) that bypass the parent order
        # write still need to re-sync the central reservation. Restricted to
        # draft/sent orders and to the fields that change what must be reserved,
        # so it never fires on confirm/invoice-time recomputes.
        if any(f in vals for f in ("product_uom_qty", "product_id", "product_uom_id")):
            orders = self.order_id.filtered(lambda o: o.state in ("draft", "sent"))
            if orders:
                orders._cc_textile_sync_central_reservation()
        return res
