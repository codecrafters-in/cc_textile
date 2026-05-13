from odoo import models
from odoo.fields import Domain


class WebsiteSnippetFilter(models.Model):
    _inherit = "website.snippet.filter"

    def _get_products(self, mode, **kwargs):
        search_domain = self.env.context.get("search_domain")
        visibility_domain = self.env["website"].get_current_website()._cc_textile_product_variant_visibility_domain()
        return super(
            WebsiteSnippetFilter,
            self.with_context(search_domain=Domain.AND([search_domain or [], visibility_domain])),
        )._get_products(mode, **kwargs)
