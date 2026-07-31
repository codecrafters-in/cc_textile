from odoo import models
from odoo.http import request


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _is_add_to_cart_allowed(self):
        """Trial visitors browse only, so nothing is addable for them.

        This drives the core cart guard and the ``/shop/product/is_add_to_cart_allowed``
        route. The real enforcement lives in the controller override -- this keeps
        the rest of website_sale consistent with it.
        """
        allowed = super()._is_add_to_cart_allowed()
        if not allowed:
            return allowed
        try:
            if request and getattr(request, "website", False):
                return not request.website.cc_textile_is_trial_visitor()
        except RuntimeError:
            return allowed
        return allowed
