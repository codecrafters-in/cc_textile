from odoo import api, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    @api.model
    def _search_get_detail(self, website, order, options):
        result = super()._search_get_detail(website, order, options)
        if website.cc_textile_is_current_user_agent():
            result["mapping"].pop("detail", None)
            result["mapping"].pop("detail_strike", None)
        return result
