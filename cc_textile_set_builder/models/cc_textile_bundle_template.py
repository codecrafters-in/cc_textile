from odoo import api, fields, models


class CcTextileBundleTemplate(models.Model):
    """Reusable set blueprint for the bundle composer.

    A template is an ordered list of roles (product categories). Picking a
    template in the composer adds a set pre-filled with one garment row per
    role, so a "Standard 3 Piece" click seeds Kurti / Bottom / Dupatta rows.
    """

    _name = 'cc.textile.bundle.template'
    _description = 'Textile Set Template'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    line_ids = fields.One2many('cc.textile.bundle.template.line', 'template_id', string='Roles')

    _name_company_uniq = models.Constraint(
        'unique(name, company_id)',
        'A set template with this name already exists.',
    )

    @api.model
    def _cc_textile_composer_payload(self, templates=None):
        if templates is None:
            templates = self.search([('company_id', 'in', [False, self.env.company.id])])
        return [
            {
                'id': template.id,
                'name': template.name,
                'lines': [
                    {
                        'role_categ_id': line.role_categ_id.id,
                        'role_name': line.label or line.role_categ_id.name,
                        'default_qty': line.default_qty,
                        'sequence': line.sequence,
                    }
                    for line in template.line_ids.sorted(lambda l: (l.sequence, l.id))
                ],
            }
            for template in templates
        ]

    @api.model
    def _cc_textile_seed_default_templates(self):
        """Seed the standard textile templates. Idempotent: existing template
        names (active or archived) are left untouched. Role categories are
        resolved by name through the composer helper so upgraded databases
        reuse their existing Kurti/Bottom/Dupatta categories.
        """
        composer = self.env['cc.textile.bundle.composer']
        seeds = [
            ('Standard 3 Piece', ['Kurti', 'Bottom', 'Dupatta']),
            ('2 Piece Set', ['Kurti', 'Bottom']),
            ('Only Kurti', ['Kurti']),
        ]
        existing = {
            template.name.lower()
            for template in self.with_context(active_test=False).search([])
        }
        for sequence, (name, roles) in enumerate(seeds, start=1):
            if name.lower() in existing:
                continue
            self.create({
                'name': name,
                'sequence': sequence * 10,
                'line_ids': [
                    (0, 0, {
                        'sequence': (index + 1) * 10,
                        'role_categ_id': composer._cc_textile_role_category(role).id,
                    })
                    for index, role in enumerate(roles)
                ],
            })


class CcTextileBundleTemplateLine(models.Model):
    _name = 'cc.textile.bundle.template.line'
    _description = 'Textile Set Template Role'
    _order = 'template_id, sequence, id'
    _rec_name = 'label'

    template_id = fields.Many2one(
        'cc.textile.bundle.template', required=True, ondelete='cascade', index=True,
    )
    sequence = fields.Integer(default=10)
    role_categ_id = fields.Many2one(
        'product.category', string='Role (Product Category)', required=True, ondelete='restrict',
        help='Garments added for this role get this product category (e.g. Kurti).',
    )
    label = fields.Char(
        compute='_compute_label', store=True, readonly=False,
        help='Role label shown in the composer. Defaults to the category name.',
    )
    default_qty = fields.Float(
        string='Qty / Set', default=1.0, digits='Product Unit', required=True,
    )

    _default_qty_positive = models.Constraint(
        'check(default_qty > 0)',
        'The quantity per set must be positive.',
    )

    @api.depends('role_categ_id')
    def _compute_label(self):
        for line in self:
            if not line.label:
                line.label = line.role_categ_id.name
