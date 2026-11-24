from odoo import api, fields, models

HSN_FIELD = 'l10n_in_hsn_code'


class ProductCategory(models.Model):
    _inherit = 'product.category'

    cc_textile_hsn_code = fields.Char(
        string='Default HSN Code',
        help='HSN/SAC code given to new products of this category (e.g. 6211 '
             'for kurtis, 6214 for dupattas). Products that already have a code '
             'keep it.',
    )


class CcTextileBundleTemplate(models.Model):
    _inherit = 'cc.textile.bundle.template'

    hsn_code = fields.Char(
        string='HSN Code',
        help='HSN/SAC code of the bundles and sets built from this template, '
             'printed on invoices (e.g. 6204 for a 3-piece suit set).',
    )


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    @api.model_create_multi
    def create(self, vals_list):
        products = super().create(vals_list)
        products._cc_textile_fill_hsn_from_category()
        return products

    def _cc_textile_fill_hsn_from_category(self):
        """Products without an HSN take their category's default one."""
        if HSN_FIELD not in self._fields:
            return
        by_code = {}
        for product in self:
            code = product.categ_id.cc_textile_hsn_code
            if code and not product[HSN_FIELD]:
                by_code.setdefault(code, self.browse())
                by_code[code] |= product
        for code, products in by_code.items():
            products.write({HSN_FIELD: code})


class CcTextileBundle(models.Model):
    _inherit = 'cc.textile.bundle'

    def _cc_textile_fill_hsn(self):
        """Give kit products without an HSN one: the bundle template's code,
        else the HSN of the kit's first component. Sets go first, so a bundle
        can fall back on its sets."""
        templates = self.env['product.template']
        if HSN_FIELD not in templates._fields:
            return
        ordered = self.filtered(lambda k: k.kind == 'set') + self.filtered(lambda k: k.kind != 'set')
        for kit in ordered:
            template = kit.sudo().product_tmpl_id
            if not template or template[HSN_FIELD]:
                continue
            code = kit.cc_textile_template_id.hsn_code
            if not code:
                code = next((
                    line.product_id.product_tmpl_id[HSN_FIELD]
                    for line in kit.line_ids.sorted('sequence')
                    if line.product_id.product_tmpl_id[HSN_FIELD]
                ), False)
            if code:
                template[HSN_FIELD] = code
