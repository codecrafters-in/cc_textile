from odoo import fields, models


class CcTextileSet(models.Model):
    _name = 'cc.textile.set'
    _description = 'Textile Set'
    _order = 'id desc'

    name = fields.Char(required=True)
    code = fields.Char(required=True, copy=False, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Combo Product',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    combo_id = fields.Many2one(
        'product.combo',
        string='Combo Choice',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    matching_attribute_ids = fields.Many2many(
        'product.attribute',
        string='Matching Attributes',
        readonly=True,
    )
    option_ids = fields.One2many('cc.textile.set.option', 'set_id', string='Options')
    option_count = fields.Integer(compute='_compute_option_count')

    def _compute_option_count(self):
        for textile_set in self:
            textile_set.option_count = len(textile_set.option_ids)

    def action_open_combo_product(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.product_tmpl_id.display_name,
            'res_model': 'product.template',
            'res_id': self.product_tmpl_id.id,
            'view_mode': 'form',
        }


class CcTextileSetOption(models.Model):
    _name = 'cc.textile.set.option'
    _description = 'Textile Set Option'
    _order = 'set_id, sequence, id'

    sequence = fields.Integer(default=10)
    set_id = fields.Many2one(
        'cc.textile.set',
        required=True,
        ondelete='cascade',
        index=True,
    )
    name = fields.Char(required=True)
    option_key = fields.Char(readonly=True, copy=False)
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Kit Product',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    product_id = fields.Many2one(
        'product.product',
        string='Kit Variant',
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
    component_summary = fields.Text(compute='_compute_component_summary')

    def _compute_component_summary(self):
        for option in self:
            if not option.bom_id:
                option.component_summary = False
                continue
            option.component_summary = '\n'.join(
                '%s x %s' % (line.product_qty, line.product_id.display_name)
                for line in option.bom_id.bom_line_ids
            )
