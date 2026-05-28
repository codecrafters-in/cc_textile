from odoo import models
from odoo.http import request


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _is_add_to_cart_allowed(self):
        try:
            if request and getattr(request, "website", False):
                if request.website.cc_textile_is_current_user_agent():
                    return False
        except RuntimeError:
            pass
        return super()._is_add_to_cart_allowed()
