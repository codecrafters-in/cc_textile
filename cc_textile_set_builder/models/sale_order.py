from odoo import api, fields, models
from odoo.tools import float_compare, float_round


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def _cart_update_line_quantity(self, line_id, quantity, **kwargs):
        order_line = self.order_line.filtered(lambda line: line.id == line_id)[:1]
        is_textile_set_line = (
            order_line.product_type == 'combo'
            and bool(order_line.product_template_id.cc_textile_set_id)
        )
        requested_quantity = quantity

        values = super()._cart_update_line_quantity(line_id, quantity, **kwargs)

        if not is_textile_set_line or requested_quantity <= 0:
            return values

        updated_line = self.order_line.filtered(lambda line: line.id == values.get('line_id'))[:1]
        if not updated_line:
            updated_line = self.order_line.filtered(lambda line: line.id == line_id)[:1]
        if not updated_line:
            return values

        actual_quantity = updated_line.product_uom_qty
        values['quantity'] = updated_line._get_displayed_quantity()
        if requested_quantity > actual_quantity:
            available_quantity = updated_line._get_displayed_quantity()
            warning = self.env._(
                "Maximum saleable quantity is %(available_qty)s right now.",
                available_qty=available_quantity,
            )
            updated_line.shop_warning = warning
            values['warning'] = warning

        return values


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    cc_textile_editable_combo_item_price = fields.Boolean(
        compute='_compute_cc_textile_editable_combo_item_price',
    )

    @api.depends(
        'combo_item_id',
        'linked_line_id.product_template_id.cc_textile_set_id',
        'linked_virtual_id',
        'order_id.order_line.product_template_id.cc_textile_set_id',
        'order_id.order_line.virtual_id',
    )
    def _compute_cc_textile_editable_combo_item_price(self):
        for line in self:
            linked_line = line.linked_line_id
            if not linked_line and line.linked_virtual_id:
                linked_line = line.order_id.order_line.filtered(
                    lambda order_line: order_line.virtual_id == line.linked_virtual_id
                )[:1]
            line.cc_textile_editable_combo_item_price = bool(
                line.combo_item_id
                and linked_line.product_template_id.cc_textile_set_id
            )

    def _get_sale_order_line_multiline_description_sale(self):
        """Append the kit/bundle component breakdown to the line description.

        A bundle is sold as a single kit line, so the products it contains are
        otherwise invisible until the delivery is exploded. Listing the
        components (quantity + own sale price) on the line description makes them
        flow through to the invoice line, the printed invoice and the website
        cart with no extra work on those surfaces.
        """
        description = super()._get_sale_order_line_multiline_description_sale()
        bundle = self.product_id.product_tmpl_id.cc_textile_bundle_id
        if bundle:
            currency = self.order_id.currency_id or self.env.company.currency_id
            component_lines = bundle._cc_textile_component_description_lines(currency=currency)
            if component_lines:
                description += '\n' + '\n'.join(component_lines)
        return description


GST_PIECE_LIMIT = 2500.0


class SaleOrderPieces(models.Model):
    _inherit = 'sale.order'

    cc_textile_has_kit_lines = fields.Boolean(
        compute='_compute_cc_textile_has_kit_lines',
        help='The order sells textile bundles/sets: show the piece columns.',
    )
    cc_textile_pcs_total = fields.Float(
        string='Total Pcs',
        compute='_compute_cc_textile_has_kit_lines',
        digits='Product Unit',
    )

    @api.depends('order_line.cc_textile_pcs_qty')
    def _compute_cc_textile_has_kit_lines(self):
        for order in self:
            kit_lines = order.order_line.filtered('cc_textile_pcs_per_unit')
            order.cc_textile_has_kit_lines = bool(kit_lines)
            order.cc_textile_pcs_total = sum(kit_lines.mapped('cc_textile_pcs_qty'))


class SaleOrderLinePieces(models.Model):
    """Bundles are priced per bundle but traded per piece: a bundle of 4 sets
    at 1,000 is 4 pcs at 250. A piece is one outfit (see
    ``cc.textile.bundle._cc_textile_piece_count``)."""

    _inherit = 'sale.order.line'

    cc_textile_kit_id = fields.Many2one(
        'cc.textile.bundle', related='product_id.product_tmpl_id.cc_textile_bundle_id',
        string='Textile Kit',
    )
    cc_textile_design_no = fields.Char(related='cc_textile_kit_id.design_no', string='Design No')
    cc_textile_size_names = fields.Char(related='cc_textile_kit_id.size_names', string='Sizes')
    cc_textile_colour_names = fields.Char(related='cc_textile_kit_id.colour_names', string='Colours')
    cc_textile_pcs_per_unit = fields.Float(
        string='Pcs / Unit',
        compute='_compute_cc_textile_pcs',
        store=True,
        digits='Product Unit',
        help='Pieces in one unit of this product: 4 for a bundle of 4 sets.',
    )
    cc_textile_pcs_qty = fields.Float(
        string='Pcs',
        compute='_compute_cc_textile_pcs',
        store=True,
        digits='Product Unit',
        help='Pieces sold: quantity x pieces per unit (2 bundles of 4 sets = 8).',
    )
    cc_textile_price_per_pc = fields.Float(
        string='Price / Pc',
        compute='_compute_cc_textile_price_per_pc',
        inverse='_inverse_cc_textile_price_per_pc',
        store=True,
        readonly=False,
        digits='Product Price',
        help='Unit price divided by the pieces in one unit. Changing it '
             'changes the unit price.',
    )

    @api.depends('product_id', 'product_uom_qty')
    def _compute_cc_textile_pcs(self):
        for line in self:
            kit = line.sudo().cc_textile_kit_id
            per_unit = kit._cc_textile_piece_count() if kit and not line.display_type else 0.0
            line.cc_textile_pcs_per_unit = per_unit
            line.cc_textile_pcs_qty = per_unit * line.product_uom_qty

    @api.depends('price_unit', 'cc_textile_pcs_per_unit')
    def _compute_cc_textile_price_per_pc(self):
        for line in self:
            pcs = line.cc_textile_pcs_per_unit
            line.cc_textile_price_per_pc = line.price_unit / pcs if pcs else 0.0

    def _cc_textile_price_per_pc_changed(self):
        """Was Price/Pc really edited? It is stored rounded (3300 / 7 =
        471.43), so it is compared with the rounded share of the unit price --
        never rewrite 3,300.00 as 471.43 x 7 = 3,300.01."""
        digits = self.env['decimal.precision'].precision_get('Product Price')
        current = float_round(self.price_unit / self.cc_textile_pcs_per_unit, precision_digits=digits)
        return float_compare(current, self.cc_textile_price_per_pc, precision_digits=digits) != 0

    def _inverse_cc_textile_price_per_pc(self):
        for line in self.filtered('cc_textile_pcs_per_unit'):
            if line._cc_textile_price_per_pc_changed():
                line.price_unit = line.cc_textile_price_per_pc * line.cc_textile_pcs_per_unit

    @api.onchange('cc_textile_price_per_pc')
    def _onchange_cc_textile_price_per_pc(self):
        if not self.cc_textile_pcs_per_unit or not self._cc_textile_price_per_pc_changed():
            return None
        self.price_unit = self.cc_textile_price_per_pc * self.cc_textile_pcs_per_unit
        five_percent = any(tax.amount == 5 for tax in self.tax_ids)
        if five_percent and self.cc_textile_price_per_pc > GST_PIECE_LIMIT:
            return {'warning': {
                'title': self.env._('Check the GST rate'),
                'message': self.env._(
                    'Garments above ₹%(limit)s per piece are taxed at 18%%, not 5%%. '
                    'This line is %(price)s per piece with 5%% GST.',
                    limit=int(GST_PIECE_LIMIT), price=self.cc_textile_price_per_pc,
                ),
            }}
        return None
