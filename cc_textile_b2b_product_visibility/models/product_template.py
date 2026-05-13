from odoo import fields, models
from odoo.http import request


class ProductTemplate(models.Model):
    _inherit = "product.template"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        "cc.textile.customer.type",
        "cc_textile_product_template_customer_type_rel",
        "product_tmpl_id",
        "customer_type_id",
        string="Visible Customer Types",
        default=lambda self: self.env["cc.textile.customer.type"].search([("active", "=", True)]),
        help="Only customers with one of these customer types can see this product on the website.",
    )
    cc_textile_visibility_country_id = fields.Many2one(
        "res.country",
        string="Textile Visibility Country",
        compute="_compute_cc_textile_visibility_country_id",
    )
    cc_textile_visible_state_ids = fields.Many2many(
        "res.country.state",
        "cc_textile_product_template_state_rel",
        "product_tmpl_id",
        "state_id",
        string="Visible States",
        domain="[('country_id', '=', cc_textile_visibility_country_id)]",
        help="Leave empty to show this product in every state. Select states to restrict website visibility by customer state.",
    )

    def _compute_cc_textile_visibility_country_id(self):
        country = self.env["website"]._cc_textile_get_visibility_country()
        for template in self:
            template.cc_textile_visibility_country_id = country

    def _cc_textile_is_visible_for_current_customer_type(self):
        customer_type = self.env["website"]._cc_textile_get_current_customer_type()
        if customer_type is None:
            return True
        if not customer_type:
            return False
        visible_templates = self.sudo().filtered(
            lambda template: customer_type.id in template.cc_textile_visible_customer_type_ids.ids
        )
        return len(visible_templates) == len(self)

    def _cc_textile_is_visible_for_current_customer_state(self):
        state = self.env["website"]._cc_textile_get_current_customer_state()
        if state is None:
            return True
        visible_templates = self.sudo().filtered(
            lambda template: (
                not template.cc_textile_visible_state_ids
                or state.id in template.cc_textile_visible_state_ids.ids
            )
        )
        return len(visible_templates) == len(self)

    def _cc_textile_is_visible_for_current_website_customer(self):
        return (
            self._cc_textile_is_visible_for_current_customer_type()
            and self._cc_textile_is_visible_for_current_customer_state()
        )


class ProductProduct(models.Model):
    _inherit = "product.product"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_customer_type_ids",
        string="Visible Customer Types",
        readonly=False,
    )
    cc_textile_visible_state_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_state_ids",
        string="Visible States",
        readonly=False,
    )

    def _is_add_to_cart_allowed(self):
        allowed = super()._is_add_to_cart_allowed()
        if not allowed:
            return allowed
        try:
            if request and getattr(request, "website", False):
                return self.product_tmpl_id._cc_textile_is_visible_for_current_website_customer()
        except RuntimeError:
            return allowed
        return allowed
