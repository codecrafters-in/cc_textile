from odoo import _, models
from odoo.exceptions import ValidationError
from odoo.tools import format_amount


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _cc_textile_min_order_shortfall(self):
        """Return the website minimum order amount when this cart is below it,
        0.0 otherwise. A configured minimum of 0 disables the check.
        """
        self.ensure_one()
        min_amount = self.website_id.cc_textile_min_order_amount
        if min_amount and self.currency_id.compare_amounts(self.amount_total, min_amount) < 0:
            return min_amount
        return 0.0

    def _is_cart_ready(self):
        # Disables the cart page checkout button while below the minimum.
        return super()._is_cart_ready() and not self._cc_textile_min_order_shortfall()

    def _check_cart_is_ready_to_be_paid(self):
        if min_amount := self._cc_textile_min_order_shortfall():
            raise ValidationError(_(
                "Your order total is below the minimum order amount of %s.",
                format_amount(self.env, min_amount, self.currency_id),
            ))
        return super()._check_cart_is_ready_to_be_paid()
