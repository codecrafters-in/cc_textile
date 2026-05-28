from odoo import api, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    def _cc_textile_is_visible_for_current_website_customer(self):
        if self.env["website"].cc_textile_is_current_user_agent():
            return True
        return super()._cc_textile_is_visible_for_current_website_customer()

    @api.model
    def _search_get_detail(self, website, order, options):
        result = super()._search_get_detail(website, order, options)
        if website.cc_textile_is_current_user_agent():
            result["mapping"].pop("detail", None)
            result["mapping"].pop("detail_strike", None)
        return result
