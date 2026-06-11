from odoo import _
from odoo.tools import format_amount

from odoo.addons.website_sale.controllers.main import WebsiteSale


class WebsiteSaleMinOrder(WebsiteSale):

    def _get_shop_payment_errors(self, order):
        errors = super()._get_shop_payment_errors(order)
        if min_amount := order._cc_textile_min_order_shortfall():
            errors.append((
                _("Minimum order amount not reached."),
                _(
                    "Your order total %(total)s is below the minimum order amount"
                    " of %(minimum)s. Please add more products to your cart.",
                    total=format_amount(order.env, order.amount_total, order.currency_id),
                    minimum=format_amount(order.env, min_amount, order.currency_id),
                ),
            ))
        return errors
