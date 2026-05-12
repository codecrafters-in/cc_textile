from odoo import fields, models


class CcTextileBundle(models.Model):
    _name = 'cc.textile.bundle'
    _description = 'Textile Bundle'
    _order = 'id desc'

    name = fields.Char(required=True)
    code = fields.Char(required=True, copy=False, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Bundle Product',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    is_published = fields.Boolean(
        string='Published on Website',
        related='product_tmpl_id.is_published',
        readonly=False,
    )
    website_published = fields.Boolean(
        string='Visible on Current Website',
        related='product_tmpl_id.website_published',
        readonly=False,
    )
    website_url = fields.Char(
        string='Website URL',
        related='product_tmpl_id.website_url',
        readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='product_tmpl_id.currency_id',
        readonly=True,
    )
    list_price = fields.Float(
        string='Sales Price',
        related='product_tmpl_id.list_price',
        readonly=False,
    )
    pricelist_rule_ids = fields.One2many(
        related='product_tmpl_id.pricelist_rule_ids',
        readonly=False,
    )
    product_variant_count = fields.Integer(
        related='product_tmpl_id.product_variant_count',
        readonly=True,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Bundle Variant',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    bom_id = fields.Many2one(
        'mrp.bom',
        string='Kit BoM',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    line_ids = fields.One2many('cc.textile.bundle.line', 'bundle_id', string='Products')
    line_count = fields.Integer(compute='_compute_line_count')
    component_summary = fields.Text(compute='_compute_component_summary')

    def _compute_line_count(self):
        for bundle in self:
            bundle.line_count = len(bundle.line_ids)

    def _compute_component_summary(self):
        for bundle in self:
            bundle.component_summary = '\n'.join(
                '%s x %s' % (line.quantity, line.product_id.display_name)
                for line in bundle.line_ids.sorted('sequence')
            )

    def action_open_bundle_product(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.product_tmpl_id.display_name,
            'res_model': 'product.template',
            'res_id': self.product_tmpl_id.id,
            'view_mode': 'form',
        }

    def website_publish_button(self):
        self.ensure_one()
        return self.product_tmpl_id.website_publish_button() if self.product_tmpl_id else False

    def open_website_url(self):
        self.ensure_one()
        return self.product_tmpl_id.open_website_url() if self.product_tmpl_id else False


class CcTextileBundleLine(models.Model):
    _name = 'cc.textile.bundle.line'
    _description = 'Textile Bundle Product'
    _order = 'bundle_id, sequence, id'

    sequence = fields.Integer(default=10)
    bundle_id = fields.Many2one(
        'cc.textile.bundle',
        required=True,
        ondelete='cascade',
        index=True,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product',
        required=True,
        ondelete='restrict',
    )
    product_tmpl_id = fields.Many2one(
        related='product_id.product_tmpl_id',
        string='Product Template',
        store=True,
    )
    quantity = fields.Float(default=1.0, required=True)
