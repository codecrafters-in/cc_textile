from odoo import models
from odoo.fields import Domain
from odoo.http import request


VISIBILITY_COUNTRY_PARAM = "cc_textile_b2b_product_visibility.visibility_country_id"


class Website(models.Model):
    _inherit = "website"

    def _cc_textile_get_visibility_country(self):
        country_id = self.env["ir.config_parameter"].sudo().get_param(
            VISIBILITY_COUNTRY_PARAM
        )
        country = self.env["res.country"].browse(int(country_id)) if country_id and country_id.isdigit() else self.env["res.country"]
        return country.exists() or self.env.ref("base.in", raise_if_not_found=False)

    def _cc_textile_get_current_customer_type(self):
        try:
            user = request.env.user if request else self.env.user
        except RuntimeError:
            user = self.env.user

        if user._is_internal():
            return None
        return user.partner_id.commercial_partner_id.cc_textile_customer_type_id

    def _cc_textile_get_current_customer_state(self):
        try:
            user = request.env.user if request else self.env.user
        except RuntimeError:
            user = self.env.user

        if user._is_internal():
            return None
        return user.partner_id.commercial_partner_id.state_id

    def _cc_textile_product_template_visibility_domain(self):
        customer_type = self._cc_textile_get_current_customer_type()
        if customer_type is None:
            customer_type_domain = Domain.TRUE
        elif customer_type:
            customer_type_domain = Domain("cc_textile_visible_customer_type_ids", "in", customer_type.id)
        else:
            customer_type_domain = Domain.FALSE

        state = self._cc_textile_get_current_customer_state()
        if state is None:
            state_domain = Domain.TRUE
        elif state:
            state_domain = Domain.OR([
                Domain("cc_textile_visible_state_ids", "=", False),
                Domain("cc_textile_visible_state_ids", "in", state.id),
            ])
        else:
            state_domain = Domain("cc_textile_visible_state_ids", "=", False)
        return Domain.AND([customer_type_domain, state_domain])

    def _cc_textile_product_variant_visibility_domain(self):
        customer_type = self._cc_textile_get_current_customer_type()
        if customer_type is None:
            customer_type_domain = Domain.TRUE
        elif customer_type:
            customer_type_domain = Domain("product_tmpl_id.cc_textile_visible_customer_type_ids", "in", customer_type.id)
        else:
            customer_type_domain = Domain.FALSE

        state = self._cc_textile_get_current_customer_state()
        if state is None:
            state_domain = Domain.TRUE
        elif state:
            state_domain = Domain.OR([
                Domain("product_tmpl_id.cc_textile_visible_state_ids", "=", False),
                Domain("product_tmpl_id.cc_textile_visible_state_ids", "in", state.id),
            ])
        else:
            state_domain = Domain("product_tmpl_id.cc_textile_visible_state_ids", "=", False)
        return Domain.AND([customer_type_domain, state_domain])

    def sale_product_domain(self):
        return Domain.AND([
            super().sale_product_domain(),
            self._cc_textile_product_template_visibility_domain(),
        ])
