from odoo import models
from odoo.fields import Domain
from odoo.http import request


class Website(models.Model):
    _inherit = "website"

    def _cc_textile_product_template_visibility_domain(self):
        if self.cc_textile_is_current_user_agent():
            return Domain.TRUE
        return super()._cc_textile_product_template_visibility_domain()

    def _cc_textile_product_variant_visibility_domain(self):
        if self.cc_textile_is_current_user_agent():
            return Domain.TRUE
        return super()._cc_textile_product_variant_visibility_domain()

    def has_ecommerce_access(self):
        if super().has_ecommerce_access():
            return True
        user = self.env.user
        if user._is_public():
            return False
        return bool(user.partner_id.commercial_partner_id.cc_textile_is_website_agent)

    def cc_textile_is_current_user_agent(self):
        try:
            user = request.env.user if request else self.env.user
        except RuntimeError:
            user = self.env.user
        if user._is_public() or user._is_internal():
            return False
        return bool(user.partner_id.commercial_partner_id.cc_textile_is_website_agent)
