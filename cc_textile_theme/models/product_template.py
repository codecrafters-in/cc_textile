from odoo import models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    def _cc_textile_card_eyebrow(self):
        """Short category label printed above the price on a product card.

        The design reference leads every card with what the item *is* ("LADIES
        3PC SUIT") before the price and the design name. The set builder files
        a kit under ``<root> / <template name>`` (e.g. ``Bundles / Ladies 3PC
        Suit``), so the child category carries that label and the root only
        says whether it is a bundle or a set -- prefer a category that has a
        parent, and fall back to the first flat one for hand-made products.

        Returns '' when the product has no website category, which the card
        templates treat as "no eyebrow line".
        """
        self.ensure_one()
        categories = self.sudo().public_categ_ids
        leaf = categories.filtered('parent_id') or categories
        return leaf[:1].name or ''


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def _cc_textile_card_eyebrow(self):
        """Variant-side shim: the dynamic snippets hand cards a product.product."""
        self.ensure_one()
        return self.product_tmpl_id._cc_textile_card_eyebrow()
