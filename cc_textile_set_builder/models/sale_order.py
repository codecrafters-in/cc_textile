from odoo import models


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
