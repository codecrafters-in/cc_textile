from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_round


class CcTextileBundleBuildWizard(models.TransientModel):
    _name = 'cc.textile.bundle.build.wizard'
    _description = 'Build Textile Bundle'

    bundle_name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    product_categ_id = fields.Many2one(
        'product.category',
        string='Product Category',
        default=lambda self: self.env.ref(
            'cc_textile_set_builder.cc_textile_bundle_product_category',
            raise_if_not_found=False,
        ),
        required=True,
    )
    public_categ_ids = fields.Many2many(
        'product.public.category',
        string='Website Categories',
        default=lambda self: self.env.ref(
            'cc_textile_set_builder.cc_textile_bundle_public_category',
            raise_if_not_found=False,
        ),
    )
    product_tmpl_ids = fields.Many2many('product.template', string='Selected Products', readonly=True)
    bundle_price = fields.Float(string='Sales Price')
    publish_website = fields.Boolean(string='Publish Website Product')
    line_ids = fields.One2many(
        'cc.textile.bundle.build.line.wizard',
        'wizard_id',
        string='Bundle Products',
    )
    final_available_qty = fields.Float(compute='_compute_final_available_qty')

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        templates, products = self._get_default_products()
        selected_templates = templates | products.product_tmpl_id

        if 'bundle_name' in fields_list and not values.get('bundle_name') and selected_templates:
            values['bundle_name'] = _('%s Bundle', selected_templates[:1].display_name)
        if 'product_tmpl_ids' in fields_list and selected_templates:
            values['product_tmpl_ids'] = [Command.set(selected_templates.ids)]
        if 'bundle_price' in fields_list and not values.get('bundle_price'):
            values['bundle_price'] = self._default_bundle_price(templates, products)
        if 'line_ids' in fields_list:
            values['line_ids'] = self._default_line_commands(templates, products)
        return values

    @api.model
    def _get_default_products(self):
        Product = self.env['product.product']
        Template = self.env['product.template']
        product_ids = set(self.env.context.get('default_product_ids') or [])
        template_ids = set(self.env.context.get('default_product_tmpl_ids') or [])

        active_model = self.env.context.get('active_model')
        active_ids = self.env.context.get('active_ids') or []
        if active_model == 'product.product':
            product_ids.update(active_ids)
        elif active_model == 'product.template':
            template_ids.update(active_ids)

        return Template.browse(list(template_ids)).exists(), Product.browse(list(product_ids)).exists()

    @api.model
    def _default_bundle_price(self, templates, products):
        priced_products = products
        for template in templates - products.product_tmpl_id:
            active_variants = template.product_variant_ids.filtered('active')
            if len(active_variants) == 1:
                priced_products |= active_variants
        return sum(priced_products.mapped('lst_price'))

    @api.model
    def _default_line_commands(self, templates, products):
        commands = []
        sequence = 10
        seen_templates = self.env['product.template']

        for product in products:
            commands.append(Command.create({
                'sequence': sequence,
                'product_tmpl_id': product.product_tmpl_id.id,
                'product_id': product.id,
                'quantity': 1.0,
            }))
            sequence += 10
            seen_templates |= product.product_tmpl_id

        for template in templates - seen_templates:
            active_variants = template.product_variant_ids.filtered('active')
            product = active_variants if len(active_variants) == 1 else self.env['product.product']
            commands.append(Command.create({
                'sequence': sequence,
                'product_tmpl_id': template.id,
                'product_id': product.id if product else False,
                'quantity': 1.0,
            }))
            sequence += 10

        return commands

    @api.depends('line_ids.possible_bundle_qty', 'line_ids.status')
    def _compute_final_available_qty(self):
        for wizard in self:
            if not wizard.line_ids or any(line.status != 'ready' for line in wizard.line_ids):
                wizard.final_available_qty = 0.0
                continue
            wizard.final_available_qty = min(wizard.line_ids.mapped('possible_bundle_qty') or [0.0])

    def action_refresh_availability(self):
        self.ensure_one()
        return self._action_reload()

    def action_create_bundle_product(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_('Add at least one product before creating the bundle.'))

        blocked_lines = self.line_ids.filtered(lambda line: line.status != 'ready')
        if blocked_lines:
            raise UserError(_(
                'Some bundle lines need review before creating the bundle:\n%s',
                '\n'.join(
                    '%s: %s' % (
                        line.product_tmpl_id.display_name or line.product_id.display_name or _('Line'),
                        line.status_message,
                    )
                    for line in blocked_lines
                ),
            ))

        code = self.env['ir.sequence'].next_by_code('cc.textile.bundle') or _('New')
        bundle = self.env['cc.textile.bundle'].create({
            'name': self.bundle_name,
            'code': code,
            'company_id': self.company_id.id,
            'line_ids': [
                Command.create({
                    'sequence': line.sequence,
                    'product_id': line.product_id.id,
                    'quantity': line.quantity,
                })
                for line in self.line_ids.sorted('sequence')
            ],
        })

        product_values = {
            'name': self.bundle_name,
            'type': 'consu',
            'is_storable': True,
            'sale_ok': True,
            'purchase_ok': False,
            'allow_out_of_stock_order': False,
            'list_price': self.bundle_price,
            'company_id': self.company_id.id,
            'categ_id': self.product_categ_id.id,
            'public_categ_ids': [Command.set(self.public_categ_ids.ids)],
            'cc_textile_bundle_id': bundle.id,
        }
        if 'website_published' in self.env['product.template']._fields:
            product_values['website_published'] = self.publish_website
        product_template = self.env['product.template'].create(product_values)
        product = product_template.product_variant_id

        bom = self.env['mrp.bom'].create({
            'code': code,
            'type': 'phantom',
            'product_tmpl_id': product_template.id,
            'product_id': product.id,
            'product_qty': 1.0,
            'product_uom_id': product_template.uom_id.id,
            'company_id': self.company_id.id,
            'bom_line_ids': [
                Command.create({
                    'product_id': line.product_id.id,
                    'product_qty': line.quantity,
                    'product_uom_id': line.product_id.uom_id.id,
                    'sequence': line.sequence,
                })
                for line in self.line_ids.sorted('sequence')
            ],
        })
        bundle.write({
            'product_tmpl_id': product_template.id,
            'product_id': product.id,
            'bom_id': bom.id,
        })
        product._cc_textile_assign_missing_barcodes()

        return {
            'type': 'ir.actions.act_window',
            'name': product_template.display_name,
            'res_model': 'product.template',
            'res_id': product_template.id,
            'view_mode': 'form',
        }

    def _action_reload(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'views': [(False, 'form')],
            'view_mode': 'form',
            'target': 'new',
        }


class CcTextileBundleBuildLineWizard(models.TransientModel):
    _name = 'cc.textile.bundle.build.line.wizard'
    _description = 'Build Textile Bundle Product'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    wizard_id = fields.Many2one(
        'cc.textile.bundle.build.wizard',
        required=True,
        ondelete='cascade',
    )
    product_tmpl_id = fields.Many2one('product.template', string='Product Template', required=True)
    product_id = fields.Many2one(
        'product.product',
        string='Product Variant',
        domain="[('product_tmpl_id', '=', product_tmpl_id)]",
    )
    quantity = fields.Float(default=1.0, required=True)
    available_qty = fields.Float(compute='_compute_status_fields')
    possible_bundle_qty = fields.Float(compute='_compute_status_fields')
    status = fields.Selection(
        [('ready', 'Ready'), ('blocked', 'Needs Review')],
        compute='_compute_status_fields',
    )
    status_message = fields.Char(compute='_compute_status_fields')

    @api.depends(
        'product_tmpl_id',
        'product_id',
        'product_id.type',
        'product_id.is_storable',
        'product_id.allow_out_of_stock_order',
        'product_id.free_qty',
        'product_id.company_id',
        'quantity',
        'wizard_id.company_id',
    )
    def _compute_status_fields(self):
        for line in self:
            available_qty = line.product_id.free_qty if line.product_id else 0.0
            possible_qty = 0.0
            status_message = _('Ready')
            blocked = False

            if not line.product_id:
                blocked = True
                active_variants = line.product_tmpl_id.product_variant_ids.filtered('active')
                status_message = (
                    _('Select one variant for this product.')
                    if len(active_variants) != 1
                    else _('Select a product variant.')
                )
            elif line.product_id.type == 'combo':
                blocked = True
                status_message = _('Bundle lines must be fixed products. Select set option kit products, not set combo products.')
            elif not line.product_id.is_storable:
                blocked = True
                status_message = _('Product must be stock tracked for bundle availability.')
            elif line.product_id.allow_out_of_stock_order:
                blocked = True
                status_message = _('Disable "Sell when Out-of-Stock" on this product to make bundle stock reliable.')
            elif line.product_id.company_id and line.product_id.company_id != line.wizard_id.company_id:
                blocked = True
                status_message = _('Product belongs to another company.')
            elif line.quantity <= 0:
                blocked = True
                status_message = _('Quantity must be greater than zero.')
            else:
                possible_qty = float_round(
                    max(available_qty, 0.0) / line.quantity,
                    precision_digits=0,
                    rounding_method='DOWN',
                )

            line.available_qty = available_qty
            line.possible_bundle_qty = possible_qty
            line.status = 'blocked' if blocked else 'ready'
            line.status_message = status_message

    @api.onchange('product_tmpl_id')
    def _onchange_product_tmpl_id(self):
        for line in self:
            line.product_id = False
            active_variants = line.product_tmpl_id.product_variant_ids.filtered('active')
            if len(active_variants) == 1:
                line.product_id = active_variants

    @api.onchange('product_id')
    def _onchange_product_id(self):
        for line in self:
            if line.product_id:
                line.product_tmpl_id = line.product_id.product_tmpl_id

    @api.constrains('quantity')
    def _check_quantity(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_('Bundle line quantity must be greater than zero.'))
