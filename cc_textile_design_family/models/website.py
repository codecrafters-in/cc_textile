from odoo import models
from odoo.fields import Domain


class Website(models.Model):
    _inherit = 'website'

    def sale_product_domain(self):
        """Collapse each design group to its cover product.

        This is website_sale's one shared product-listing domain, so the single
        condition covers the shop grid, the shop search, the "does this
        category have products" check behind the category menu and the sitemap.
        It deliberately does **not** reach ``/shop/<product>``, which has its
        own published/visibility gate -- a hidden sibling still has a working
        page, which is exactly what the Colour/Size row on the cover's page
        links to.
        """
        return Domain.AND([
            super().sale_product_domain(),
            Domain('cc_textile_design_is_cover', '=', True),
        ])
