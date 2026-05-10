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
                "Only %(available_qty)s %(set_word)s available for %(product_name)s.",
                available_qty=available_quantity,
                set_word=self.env._("set") if available_quantity == 1 else self.env._("sets"),
                product_name=updated_line.product_id.display_name,
            )
            updated_line.shop_warning = warning
            values['warning'] = warning

        return values
