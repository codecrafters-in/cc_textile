from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class CcTextileBundleComposerInventory(models.TransientModel):
    """Purchase leg of the bundle composer.

    When the "purchasing this stock now" toggle is on, the entered stock
    arrives through a confirmed + received purchase order instead of a plain
    inventory adjustment, so valuation carries the real purchase cost and the
    vendor bill stays pending as usual.

    The PO can be expressed at three granularities (``purchase['granularity']``):

    - ``bundle``: one line with the bundle kit product; receiving explodes it
      into the garment pieces via the phantom BoM chain (purchase_mrp).
    - ``set``: one line per set kit product, each with its own qty/price;
      receiving explodes each set into its pieces.
    - ``piece`` (default, backward compatible): one line per garment variant
      with its summed on-hand quantity and per-piece cost.
    """

    _inherit = 'cc.textile.bundle.composer'

    @api.model
    def _cc_textile_composer_apply_inventory(self, build_result, payload):
        purchase = payload.get('purchase') or {}
        if not purchase.get('enabled'):
            return super()._cc_textile_composer_apply_inventory(build_result, payload)
        plan = build_result['stock_plan']
        purchase_order = self._cc_textile_composer_apply_purchase(build_result, plan, purchase)
        build_result['purchase_order'] = purchase_order
        if plan.get('splits'):
            build_result['split_picking'] = self._cc_textile_composer_transfer_splits(
                build_result['bundle'], purchase_order, plan
            )

    @api.model
    def _cc_textile_composer_purchase_lines(self, build_result, plan, purchase):
        """Resolve the (product, qty, price_unit_or_None) tuples for the PO."""
        granularity = purchase.get('granularity') or 'piece'
        if granularity == 'bundle':
            bundle = build_result['bundle']
            qty = float(purchase.get('bundle_qty') or 0)
            if qty <= 0:
                raise UserError(_('Enter how many bundles you are purchasing.'))
            price = float(purchase.get('bundle_price') or 0)
            return [(bundle.product_id, qty, price or None)]
        if granularity == 'set':
            set_results = build_result.get('sets') or []
            lines = []
            for entry in purchase.get('set_lines') or []:
                index = entry.get('index')
                qty = float(entry.get('qty') or 0)
                if qty <= 0 or index is None:
                    continue
                index = int(index)
                if not 0 <= index < len(set_results):
                    continue
                set_bundle = set_results[index]['set_bundle']
                if not set_bundle.product_id:
                    continue
                price = float(entry.get('price') or 0)
                lines.append((set_bundle.product_id, qty, price or None))
            if not lines:
                raise UserError(_('Enter the set quantities you are purchasing.'))
            return lines
        # piece granularity
        qty_by_variant = {
            variant_id: qty for variant_id, qty in plan['qty_by_variant'].items() if qty > 0
        }
        if not qty_by_variant:
            raise UserError(_('Enter on-hand quantities to purchase.'))
        Product = self.env['product.product']
        return [
            (Product.browse(variant_id), qty,
             plan['cost_by_variant'].get(variant_id) or None)
            for variant_id, qty in qty_by_variant.items()
        ]

    @api.model
    def _cc_textile_composer_apply_purchase(self, build_result, plan, purchase):
        """Create, confirm and receive a PO for the chosen granularity."""
        vendor = self.env['res.partner'].browse(purchase.get('vendor_id') or 0).exists()
        if not vendor:
            raise UserError(_('Choose a vendor to purchase this stock from.'))
        lines = self._cc_textile_composer_purchase_lines(build_result, plan, purchase)

        company = self.env.company
        bundle = build_result['bundle']
        location = plan['location'] or self._cc_textile_default_stock_location()
        warehouse = location.warehouse_id
        picking_type = warehouse.in_type_id if warehouse and warehouse.in_type_id else (
            self.env['purchase.order']._get_picking_type(company.id)
        )
        purchase_order = self.env['purchase.order'].with_company(company).create({
            'partner_id': vendor.id,
            'company_id': company.id,
            'picking_type_id': picking_type.id,
            'origin': bundle.code,
            'partner_ref': (purchase.get('ref') or '').strip() or False,
            'date_order': fields.Datetime.to_datetime(purchase.get('date'))
                          or fields.Datetime.now(),
        })
        purchase_lines = self.env['purchase.order.line']
        for product, qty, price in lines:
            values = purchase_lines._prepare_purchase_order_line(
                product, qty, product.uom_id, company, vendor, purchase_order,
            )
            values['order_id'] = purchase_order.id
            if price:
                values['price_unit'] = price
            purchase_lines.create(values)

        purchase_order.button_confirm()
        self._cc_textile_composer_receive_purchase(purchase_order, location)
        return purchase_order

    @api.model
    def _cc_textile_composer_transfer_splits(self, bundle, purchase_order, plan):
        """Move the split bundles out of the main location, where the PO was
        received, with one validated internal transfer."""
        location = plan['location'] or self._cc_textile_default_stock_location()
        received = {}
        for move in purchase_order.picking_ids.move_ids.filtered(
            lambda move: move.state == 'done' and move.location_dest_id == location
        ):
            received[move.product_id.id] = received.get(move.product_id.id, 0.0) + move.product_qty
        allocation = self._cc_textile_composer_split_quantities(
            bundle, received, location, plan['splits']
        )[1:]
        warehouse = location.warehouse_id
        picking_type = warehouse.int_type_id if warehouse else self.env['stock.picking.type'].search([
            ('code', '=', 'internal'), ('company_id', '=', self.env.company.id),
        ], limit=1)
        if not picking_type:
            raise UserError(_('No internal transfer operation type found to split the stock.'))
        Picking = self.env['stock.picking']
        pickings = Picking
        for destination, quantities in allocation:
            moves = [
                Command.create({
                    'product_id': variant_id,
                    'product_uom_qty': qty,
                    'product_uom': self.env['product.product'].browse(variant_id).uom_id.id,
                    'location_id': location.id,
                    'location_dest_id': destination.id,
                })
                for variant_id, qty in quantities.items() if qty
            ]
            if not moves:
                continue
            picking = Picking.create({
                'picking_type_id': picking_type.id,
                'location_id': location.id,
                'location_dest_id': destination.id,
                'origin': bundle.code,
                'move_ids': moves,
            })
            picking.action_confirm()
            for move in picking.move_ids:
                move.quantity = move.product_uom_qty
            picking.with_context(skip_backorder=True).button_validate()
            pickings |= picking
        return pickings

    @api.model
    def _cc_textile_composer_receive_purchase(self, purchase_order, location):
        """Validate the PO receipt straight into the chosen leaf location."""
        pickings = purchase_order.picking_ids.filtered(
            lambda picking: picking.state not in ('done', 'cancel')
        )
        for picking in pickings:
            moves = picking.move_ids.filtered(
                lambda move: move.state not in ('done', 'cancel')
            )
            if not moves:
                continue
            picking.location_dest_id = location
            moves.write({'location_dest_id': location.id})
            moves.move_line_ids.write({'location_dest_id': location.id})
            for move in moves:
                move.quantity = move.product_uom_qty
            picking.with_context(skip_backorder=True).button_validate()
            # Multi-step reception: the chained internal moves would start from
            # a transfer location the goods never reached -- drop them.
            chained = moves.move_dest_ids.filtered(
                lambda move: move.state not in ('done', 'cancel')
            )
            if chained:
                chained._action_cancel()
