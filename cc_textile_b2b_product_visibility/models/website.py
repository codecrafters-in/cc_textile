from odoo import models
from odoo.fields import Domain
from odoo.http import request


class Website(models.Model):
    _inherit = "website"

    def _cc_textile_get_current_customer_type(self):
        try:
            user = request.env.user if request else self.env.user
        except RuntimeError:
            user = self.env.user

        if user._is_internal():
            return None
        return user.partner_id.commercial_partner_id.cc_textile_customer_type_id

    def _cc_textile_product_template_visibility_domain(self):
        customer_type = self._cc_textile_get_current_customer_type()
        if customer_type is None:
            return Domain.TRUE
        if not customer_type:
            return Domain.FALSE
        return Domain("cc_textile_visible_customer_type_ids", "in", customer_type.id)

    def _cc_textile_product_variant_visibility_domain(self):
        customer_type = self._cc_textile_get_current_customer_type()
        if customer_type is None:
            return Domain.TRUE
        if not customer_type:
            return Domain.FALSE
        return Domain("product_tmpl_id.cc_textile_visible_customer_type_ids", "in", customer_type.id)

    def sale_product_domain(self):
        return Domain.AND([
            super().sale_product_domain(),
            self._cc_textile_product_template_visibility_domain(),
        ])
