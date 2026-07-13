from collections import defaultdict

from odoo import api, fields, models
from odoo.tools import float_is_zero, float_round


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    cc_textile_has_delivery_summary = fields.Boolean(
        string='Has Textile Delivery Summary',
        compute='_compute_cc_textile_delivery_summary',
    )
    cc_textile_delivery_summary_data = fields.Json(
        string='Delivery Summary',
        compute='_compute_cc_textile_delivery_summary',
    )

    @api.depends(
        'move_ids.state',
        'move_ids.product_id',
        'move_ids.product_uom',
        'move_ids.product_uom_qty',
        'move_ids.quantity',
        'move_ids.bom_line_id',
        'move_ids.bom_line_id.bom_id',
        'move_ids.bom_line_id.bom_id.product_id',
        'move_ids.bom_line_id.bom_id.product_tmpl_id',
        'move_ids.sale_line_id',
        'move_ids.sale_line_id.product_template_id',
        'move_ids.sale_line_id.product_template_id.cc_textile_set_option_id',
        'move_ids.sale_line_id.product_template_id.cc_textile_bundle_id',
    )
    def _compute_cc_textile_delivery_summary(self):
        for picking in self:
            kit_rows, normal_rows = picking._cc_textile_get_delivery_summary_rows()
            rows = kit_rows + normal_rows
            picking.cc_textile_has_delivery_summary = bool(kit_rows)
            picking.cc_textile_delivery_summary_data = (
                picking._cc_textile_prepare_delivery_summary_data(rows) if kit_rows else False
            )

    def _cc_textile_get_delivery_summary_rows(self):
        self.ensure_one()
        kit_groups = {}
        normal_moves = self.env['stock.move']
        for move in self.move_ids.filtered(lambda stock_move: stock_move.state != 'cancel'):
            kit_product = move._cc_textile_get_delivery_summary_kit_product()
            if kit_product:
                # No BoM in the key: a bundle of sets (kit of kits) explodes
                # into moves whose bom_line_id spans one BoM per nested set,
                # yet they are all the same customer-facing product.
                key = (kit_product.id, move.sale_line_id.id or 0)
                group = kit_groups.setdefault(key, {
                    'type': 'kit',
                    'product': kit_product,
                    'name': kit_product.display_name,
                    'uom': kit_product.uom_id,
                    'moves': self.env['stock.move'],
                })
                group['moves'] |= move
            elif not move.bom_line_id:
                normal_moves |= move

        if not kit_groups:
            return [], []

        rows = []
        for group in kit_groups.values():
            moves = group['moves']
            group['demand_qty'] = moves._cc_textile_compute_kit_quantity(
                'product_uom_qty', kit_product=group['product']
            )
            group['quantity'] = moves._cc_textile_compute_kit_quantity(
                'quantity', kit_product=group['product']
            )
            group['component_count'] = len(moves.bom_line_id)
            group['status'] = self._cc_textile_get_summary_status(
                moves, group['demand_qty'], group['quantity'], group['uom']
            )
            rows.append(group)

        normal_groups = {}
        for move in normal_moves:
            key = (move.product_id.id, move.sale_line_id.id or 0, move.description_picking or '')
            group = normal_groups.setdefault(key, {
                'type': 'product',
                'product': move.product_id,
                'name': move.product_id.display_name,
                'uom': move.product_uom,
                'demand_qty': 0.0,
                'quantity': 0.0,
                'moves': self.env['stock.move'],
            })
            group['demand_qty'] += move.product_uom_qty
            group['quantity'] += move.quantity
            group['moves'] |= move

        for group in normal_groups.values():
            group['component_count'] = False
            group['status'] = self._cc_textile_get_summary_status(
                group['moves'], group['demand_qty'], group['quantity'], group['uom']
            )

        return rows, list(normal_groups.values())

    def _cc_textile_get_summary_status(self, moves, demand_qty, quantity, uom):
        if moves and all(move.state == 'done' for move in moves):
            return 'Done'
        quantity_ready = float_round(quantity, precision_rounding=uom.rounding) >= float_round(
            demand_qty,
            precision_rounding=uom.rounding,
        )
        if not float_is_zero(demand_qty, precision_rounding=uom.rounding) and (
            quantity_ready
        ):
            return 'Ready'
        if not float_is_zero(quantity, precision_rounding=uom.rounding):
            return 'Partial'
        return 'Waiting'

    def _cc_textile_prepare_delivery_summary_data(self, rows):
        return {
            'empty_message': 'No customer-facing products to show.',
            'rows': [
                {
                    'key': '%s-%s-%s' % (index, row.get('type'), row.get('product').id),
                    'type': row.get('type'),
                    'product_id': row.get('product').id,
                    'product_name': row.get('name') or '',
                    'demand_qty': row.get('demand_qty') or 0.0,
                    'demand_qty_display': self._cc_textile_format_quantity(
                        row.get('demand_qty') or 0.0,
                        row.get('uom'),
                    ),
                    'quantity': row.get('quantity') or 0.0,
                    'quantity_display': self._cc_textile_format_quantity(row.get('quantity') or 0.0, row.get('uom')),
                    'uom_name': row.get('uom').name if row.get('uom') else '',
                    'status': row.get('status') or '',
                    'component_label': self._cc_textile_get_component_label(row.get('component_count')),
                }
                for index, row in enumerate(rows)
            ],
        }

    def _cc_textile_get_component_label(self, component_count):
        if not component_count:
            return ''
        return '%s item%s' % (component_count, '' if component_count == 1 else 's')

    def _cc_textile_format_quantity(self, quantity, uom):
        rounded = float_round(quantity, precision_rounding=uom.rounding) if uom else quantity
        return '%g' % rounded


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _cc_textile_get_delivery_summary_kit_product(self):
        self.ensure_one()
        kit_product = self._cc_textile_get_template_delivery_summary_product(
            self.sale_line_id.product_template_id
        )
        if kit_product:
            return kit_product
        bom = self.bom_line_id.bom_id
        if bom.type != 'phantom':
            return self.env['product.product']
        return self._cc_textile_get_template_delivery_summary_product(
            bom.product_id.product_tmpl_id or bom.product_tmpl_id
        )

    def _cc_textile_get_template_delivery_summary_product(self, template):
        if not template:
            return self.env['product.product']
        option = template.cc_textile_set_option_id
        if option:
            return option.product_id
        bundle = template.cc_textile_bundle_id
        if bundle:
            return bundle.product_id
        return self.env['product.product']

    def _cc_textile_compute_kit_quantity(self, quantity_field, kit_product=None):
        unit_factors = self._cc_textile_kit_unit_factors(kit_product)
        quantities_by_bom_line = defaultdict(float)
        for move in self.filtered('bom_line_id'):
            bom_line = move.bom_line_id
            quantity = move[quantity_field]
            quantities_by_bom_line[bom_line] += move.product_uom._compute_quantity(
                quantity,
                bom_line.product_uom_id,
            )
        ratios = []
        for bom_line, quantity in quantities_by_bom_line.items():
            per_kit_qty = unit_factors.get(bom_line, bom_line.product_qty)
            if float_is_zero(per_kit_qty, precision_rounding=bom_line.product_uom_id.rounding):
                continue
            ratios.append(quantity / per_kit_qty)
        return min(ratios) if ratios else 0.0

    def _cc_textile_kit_unit_factors(self, kit_product):
        """Component quantity per ONE kit, keyed by leaf BoM line.

        A bundle of sets explodes recursively: the moves' bom_line_id belong to
        the nested set BoMs, and each leaf quantity is the product of the whole
        chain (bundle line qty x set line qty). Exploding the kit's own phantom
        BoM for a single unit yields exactly those per-kit leaf quantities.
        Falls back to {} (caller then divides by the raw BoM line quantity,
        correct for flat kits) when no phantom BoM is resolvable.
        """
        if not kit_product:
            return {}
        bom = self.env['mrp.bom'].sudo()._bom_find(
            kit_product,
            company_id=(self.company_id[:1].id or self.env.company.id),
            bom_type='phantom',
        )[kit_product]
        if not bom:
            return {}
        factor = kit_product.uom_id._compute_quantity(1.0, bom.product_uom_id) / bom.product_qty
        _dummy, leaf_lines = bom.sudo().explode(kit_product, factor)
        unit_factors = defaultdict(float)
        for bom_line, line_data in leaf_lines:
            unit_factors[bom_line] += line_data['qty']
        return unit_factors
