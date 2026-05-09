from odoo import models


class Website(models.Model):
    _inherit = "website"

    def has_ecommerce_access(self):
        if not super().has_ecommerce_access():
            return False
        user = self.env.user
        if user._is_public():
            return False
        if user._is_internal():
            return True
        return user.partner_id.cc_textile_is_approved_for_shop()
