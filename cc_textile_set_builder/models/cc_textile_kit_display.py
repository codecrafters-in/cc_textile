from odoo import api, models

KIT_ATTRS_CTX = 'cc_textile_kit_attrs'


def _kit_suffix(kit, name):
    """Sizes and colours not already spelled out in the name (a set is
    usually named "Set 9079 XL PINK" already)."""
    lowered = (name or '').lower()
    parts = [
        part for part in (kit.size_names, kit.colour_names)
        if part and not all(token.strip().lower() in lowered for token in part.split(','))
    ]
    return ' · '.join(parts)


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    @api.depends_context(KIT_ATTRS_CTX)
    def _compute_display_name(self):
        """On the order line's product field only, tell look-alike bundles
        apart: "Design 9079 · XL · Pink, Blue". The stored name is untouched."""
        super()._compute_display_name()
        if not self.env.context.get(KIT_ATTRS_CTX):
            return
        for template in self:
            kit = template.sudo().cc_textile_bundle_id
            suffix = kit and _kit_suffix(kit, template.display_name)
            if suffix:
                template.display_name = '%s · %s' % (template.display_name, suffix)


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.depends_context(KIT_ATTRS_CTX)
    def _compute_display_name(self):
        super()._compute_display_name()
        if not self.env.context.get(KIT_ATTRS_CTX):
            return
        for product in self:
            kit = product.sudo().product_tmpl_id.cc_textile_bundle_id
            suffix = kit and _kit_suffix(kit, product.display_name)
            if suffix:
                product.display_name = '%s · %s' % (product.display_name, suffix)
