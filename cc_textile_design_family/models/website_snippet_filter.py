from odoo import models

# The field that says "this product is its design's cover", keyed by the model
# a product snippet filter can be built on.
COVER_FIELD_BY_MODEL = {
    'product.product': 'product_tmpl_id.cc_textile_design_is_cover',
    'product.template': 'cc_textile_design_is_cover',
}


class WebsiteSnippetFilter(models.Model):
    _inherit = 'website.snippet.filter'

    def _prepare_values(self, limit=None, search_domain=None, **options):
        """One card per design in every dynamic product snippet.

        Hooked here rather than on ``_get_products`` because a snippet filter
        reaches its records two different ways and only one of them goes
        through that method:

        * ``action_server_id`` -- Recently Sold, Recently Viewed and the
          cross-selling blocks -- runs a server action that calls
          ``_get_products``, which reads this ``search_domain`` back out of
          the context;
        * ``filter_id`` -- the native "Newest Products" behind the **Products**
          snippet, and this project's "Design of the Day" behind the theme's
          **Design Grid** block -- is searched straight from
          ``website.snippet.filter._prepare_values`` and never reaches
          ``_get_products`` at all.

        Feeding the domain in here catches both.

        ``search_domain`` is deliberately kept a plain **list**: website_sale's
        own override of this method finds its ``'hide_variants'`` marker with
        ``in`` and drops it with ``list.remove``, neither of which a ``Domain``
        object supports. Appending a leaf to the end of a prefix-notation list
        is safe -- Odoo normalises the leftovers into an implicit AND.
        """
        self and self.ensure_one()
        model_name = options.get('res_model') or (self.filter_id.sudo().model_id if self else None)
        cover_field = COVER_FIELD_BY_MODEL.get(model_name)
        if cover_field:
            search_domain = list(search_domain or []) + [(cover_field, '=', True)]
        return super()._prepare_values(limit=limit, search_domain=search_domain, **options)
