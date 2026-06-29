from odoo import api, fields, models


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
