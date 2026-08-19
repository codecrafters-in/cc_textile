from odoo import models
from odoo.fields import Domain

# The visibility domain to apply, keyed by the model a snippet filter can be
# built on. product.product has to reach the flags through its template.
VISIBILITY_DOMAIN_BY_MODEL = {
    "product.product": "_cc_textile_product_variant_visibility_domain",
    "product.template": "_cc_textile_product_template_visibility_domain",
}


class WebsiteSnippetFilter(models.Model):
    _inherit = "website.snippet.filter"

    def _prepare_values(self, limit=None, search_domain=None, **options):
        """Apply customer-type/state visibility to *every* product snippet.

        A snippet filter fetches its records two different ways and the
        ``_get_products`` override below only covers one of them: filters built
        on an ``action_server_id``. A filter built on an ``ir.filters``
        (``filter_id``) -- the native "Newest Products" behind the Products
        snippet, and "Design of the Day" behind the theme's Design Grid -- is
        searched straight from ``website.snippet.filter._prepare_values``,
        which never calls ``_get_products``. Those snippets were therefore
        showing products the visitor's customer type is not allowed to see.

        The two hooks overlap on purpose for the action_server_id path: the
        domain is simply ANDed twice, which costs nothing and keeps
        ``_get_products`` safe for any caller that reaches it directly.

        ``search_domain`` must stay a plain **list** here -- website_sale's own
        override looks for its ``'hide_variants'`` marker with ``in`` and drops
        it with ``list.remove``.
        """
        self and self.ensure_one()
        model_name = options.get("res_model") or (self.filter_id.sudo().model_id if self else None)
        domain_builder = VISIBILITY_DOMAIN_BY_MODEL.get(model_name)
        if domain_builder:
            website = self.env["website"].get_current_website()
            visibility_domain = getattr(website, domain_builder)()
            search_domain = list(search_domain or []) + list(visibility_domain)
        return super()._prepare_values(limit=limit, search_domain=search_domain, **options)

    def _get_products(self, mode, **kwargs):
        search_domain = self.env.context.get("search_domain")
        visibility_domain = self.env["website"].get_current_website()._cc_textile_product_variant_visibility_domain()
        return super(
            WebsiteSnippetFilter,
            self.with_context(search_domain=Domain.AND([search_domain or [], visibility_domain])),
        )._get_products(mode, **kwargs)
