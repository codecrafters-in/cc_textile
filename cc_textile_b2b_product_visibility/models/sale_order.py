from odoo import _, models
from odoo.http import request


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _cc_textile_remove_unavailable_visibility_lines(self):
        hidden_lines = self.order_line.filtered(
            lambda line: line.product_id
            and not line.product_id.product_tmpl_id._cc_textile_is_visible_for_current_website_customer()
        )
        if not hidden_lines:
            return False

        (hidden_lines | hidden_lines.linked_line_id).unlink()
        self.shop_warning = _("Some products are not available for your customer profile.")
        try:
            if request:
                request.session["website_sale_cart_quantity"] = self.cart_quantity
        except RuntimeError:
            pass
        return True

    def _cc_textile_remove_unavailable_customer_type_lines(self):
        return self._cc_textile_remove_unavailable_visibility_lines()

    def _verify_updated_quantity(self, order_line, product_id, new_qty, uom_id, **kwargs):
        quantity, warning = super()._verify_updated_quantity(
            order_line,
            product_id,
            new_qty,
            uom_id,
            **kwargs,
        )
        if new_qty <= 0:
            return quantity, warning

        product = self.env["product.product"].browse(product_id).exists()
        if product and not product.product_tmpl_id._cc_textile_is_visible_for_current_website_customer():
            return 0, _("%s is not available for your customer profile.", product.display_name)
        return quantity, warning

    def _verify_cart_after_update(self):
        result = super()._verify_cart_after_update()
        self._cc_textile_remove_unavailable_visibility_lines()
        return result
