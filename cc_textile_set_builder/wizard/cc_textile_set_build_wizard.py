import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command


class CcTextileSetBuildWizard(models.TransientModel):
    _name = 'cc.textile.set.build.wizard'
    _description = 'Build Textile Set'

    set_name = fields.Char(required=True)
    set_price = fields.Float(string='Sales Price')
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    product_categ_id = fields.Many2one(
        'product.category',
        string='Product Category',
        default=lambda self: self.env.ref(
            'cc_textile_set_builder.cc_textile_set_product_category',
            raise_if_not_found=False,
        ),
        required=True,
    )
    public_categ_ids = fields.Many2many(
        'product.public.category',
        string='Website Categories',
        default=lambda self: self.env.ref(
            'cc_textile_set_builder.cc_textile_set_public_category',
            raise_if_not_found=False,
        ),
    )
    product_tmpl_ids = fields.Many2many('product.template', string='Selected Products', readonly=True)
    matching_attribute_ids = fields.Many2many(
        'product.attribute',
        string='Matching Attributes',
        help='Attributes used to create set options. Components that do not have an attribute are treated as common for that attribute.',
    )
    publish_website = fields.Boolean(
        string='Publish Website Product',
        help='If enabled, the generated combo product is published immediately. Kit option products are never published by this wizard.',
    )
    component_line_ids = fields.One2many(
        'cc.textile.set.build.component.wizard',
        'wizard_id',
        string='Components',
    )
    option_line_ids = fields.One2many(
        'cc.textile.set.build.option.wizard',
        'wizard_id',
        string='Preview Options',
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        templates = self.env['product.template'].browse(
            self.env.context.get('active_ids') or values.get('product_tmpl_ids') or []
        ).exists()
        if not templates:
            return values

        if 'set_name' in fields_list and not values.get('set_name'):
            values['set_name'] = templates[:1].display_name
        if 'product_tmpl_ids' in fields_list:
            values['product_tmpl_ids'] = [Command.set(templates.ids)]
        if 'set_price' in fields_list and not values.get('set_price'):
            values['set_price'] = sum(templates.mapped('list_price'))
        if 'component_line_ids' in fields_list:
            role_names = self._default_role_names(len(templates))
            values['component_line_ids'] = [
                Command.create({
                    'sequence': index * 10,
                    'role_name': role_names[index] if index < len(role_names) else _('Component %s') % (index + 1),
                    'product_tmpl_id': template.id,
                    'quantity': 1.0,
                    'match_mode': 'auto',
                    'required': True,
                })
                for index, template in enumerate(templates)
            ]
        if 'matching_attribute_ids' in fields_list:
            values['matching_attribute_ids'] = [Command.set(self._default_matching_attributes(templates).ids)]
        return values

    @api.model
    def _default_role_names(self, count):
        if count == 3:
            return [_('Top'), _('Bottom'), _('Dupatta')]
        return [_('Component %s') % (index + 1) for index in range(count)]

    @api.model
    def _default_matching_attributes(self, templates):
        attribute_counts = {}
        for template in templates:
            for attribute in template.attribute_line_ids.attribute_id:
                attribute_counts[attribute.id] = attribute_counts.get(attribute.id, 0) + 1
        shared_attributes = self.env['product.attribute']
        for attribute_id, count in attribute_counts.items():
            if count > 1:
                shared_attributes |= self.env['product.attribute'].browse(attribute_id)
        return shared_attributes or templates.attribute_line_ids.attribute_id

    def action_refresh_preview(self):
        self.ensure_one()
        self._validate_component_templates()
        option_commands = []
        for sequence, option_data in enumerate(self._prepare_option_preview_values(), start=1):
            option_commands.append(Command.create({
                'sequence': sequence * 10,
                'include': option_data['status'] == 'ready',
                'name': option_data['name'],
                'option_key': option_data['option_key'],
                'component_line_ids': [
                    Command.create(component_values)
                    for component_values in option_data['components']
                ],
            }))
        self.write({'option_line_ids': [Command.clear()] + option_commands})
        return self._action_reload()

    def action_create_set_product(self):
        self.ensure_one()
        self._validate_component_templates()
        self._validate_selected_component_products()
        included_options = self.option_line_ids.filtered('include')
        if not included_options:
            raise UserError(_('Select at least one preview option before creating the set product.'))
        blocked_options = included_options.filtered(lambda option: option.status != 'ready')
        if blocked_options:
            raise UserError(_(
                'Some selected options are not ready. Fix the missing or ambiguous component products first:\n%s',
                '\n'.join(blocked_options.mapped('name')),
            ))

        code = self.env['ir.sequence'].next_by_code('cc.textile.set') or _('New')
        textile_set = self.env['cc.textile.set'].create({
            'name': self.set_name,
            'code': code,
            'company_id': self.company_id.id,
            'matching_attribute_ids': [Command.set(self.matching_attribute_ids.ids)],
        })

        combo_items = []
        option_records = self.env['cc.textile.set.option']
        for option in included_options.sorted('sequence'):
            option_record, kit_product = self._create_option_product_and_bom(textile_set, option)
            option_record.product_tmpl_id.cc_textile_set_option_id = option_record.id
            combo_items.append(Command.create({
                'product_id': kit_product.id,
                'extra_price': option.extra_price,
            }))
            option_records |= option_record

        combo = self.env['product.combo'].create({
            'name': self._combo_choice_name(),
            'company_id': self.company_id.id,
            'combo_item_ids': combo_items,
        })
        combo_product_values = {
            'name': self.set_name,
            'type': 'combo',
            'sale_ok': True,
            'purchase_ok': False,
            'list_price': self.set_price,
            'company_id': self.company_id.id,
            'categ_id': self.product_categ_id.id,
            'public_categ_ids': [Command.set(self.public_categ_ids.ids)],
            'cc_textile_set_id': textile_set.id,
            'combo_ids': [Command.set(combo.ids)],
        }
        if 'website_published' in self.env['product.template']._fields:
            combo_product_values['website_published'] = self.publish_website
        combo_product = self.env['product.template'].create(combo_product_values)
        textile_set.write({
            'product_tmpl_id': combo_product.id,
            'combo_id': combo.id,
        })
        combo_product.product_variant_ids._cc_textile_assign_missing_barcodes()
        option_records.mapped('product_id')._cc_textile_assign_missing_barcodes()
        option_records._compute_combo_item_id()

        return {
            'type': 'ir.actions.act_window',
            'name': combo_product.display_name,
            'res_model': 'product.template',
            'res_id': combo_product.id,
            'view_mode': 'form',
        }

    def _validate_component_templates(self):
        combo_components = self.component_line_ids.product_tmpl_id.filtered(lambda template: template.type == 'combo')
        if combo_components:
            raise UserError(_('Combo products cannot be used as textile set components: %s', ', '.join(combo_components.mapped('display_name'))))
        wrong_company = self.component_line_ids.product_tmpl_id.filtered(
            lambda template: template.company_id and template.company_id != self.company_id
        )
        if wrong_company:
            raise UserError(_('Some components belong to another company: %s', ', '.join(wrong_company.mapped('display_name'))))

    def _validate_selected_component_products(self):
        products = self.option_line_ids.filtered('include').component_line_ids.product_id
        wrong_company = products.filtered(lambda product: product.company_id and product.company_id != self.company_id)
        if wrong_company:
            raise UserError(_('Some selected component variants belong to another company: %s', ', '.join(wrong_company.mapped('display_name'))))

    def _create_option_product_and_bom(self, textile_set, option):
        kit_values = {
            'name': '%s - %s' % (self.set_name, option.name),
            'type': 'consu',
            'is_storable': True,
            'sale_ok': True,
            'purchase_ok': False,
            'allow_out_of_stock_order': False,
            'list_price': 0.0,
            'company_id': self.company_id.id,
            'categ_id': self.product_categ_id.id,
            'public_categ_ids': [Command.set(self.public_categ_ids.ids)],
        }
        if 'website_published' in self.env['product.template']._fields:
            kit_values['website_published'] = False
        kit_template = self.env['product.template'].with_context(skip_cc_textile_auto_barcode=True).create(kit_values)
        kit_product = kit_template.product_variant_id

        option_record = self.env['cc.textile.set.option'].create({
            'sequence': option.sequence,
            'set_id': textile_set.id,
            'name': option.name,
            'option_key': option.option_key,
            'product_tmpl_id': kit_template.id,
            'product_id': kit_product.id,
        })
        bom = self.env['mrp.bom'].create({
            'code': '%s - %s' % (textile_set.code, option.name),
            'type': 'phantom',
            'product_tmpl_id': kit_template.id,
            'product_id': kit_product.id,
            'product_qty': 1.0,
            'product_uom_id': kit_template.uom_id.id,
            'company_id': self.company_id.id,
            'bom_line_ids': [
                Command.create({
                    'product_id': component.product_id.id,
                    'product_qty': component.quantity,
                    'product_uom_id': component.product_id.uom_id.id,
                    'sequence': component.sequence,
                })
                for component in option.component_line_ids.sorted('sequence')
            ],
        })
        option_record.bom_id = bom.id
        return option_record, kit_product

    def _prepare_option_preview_values(self):
        self.ensure_one()
        component_lines = self.component_line_ids.filtered('product_tmpl_id').sorted('sequence')
        if not component_lines:
            raise UserError(_('Select at least one component product template.'))

        option_keys = self._build_option_keys(component_lines)
        preview_values = []
        for option_key in option_keys:
            component_values = []
            for component in component_lines:
                product, note = self._match_component_product(component, option_key)
                component_values.append({
                    'sequence': component.sequence,
                    'wizard_component_id': component.id,
                    'role_name': component.role_name,
                    'product_tmpl_id': component.product_tmpl_id.id,
                    'product_id': product.id if product else False,
                    'quantity': component.quantity,
                    'required': component.required,
                    'match_note': note,
                })
            status = 'ready' if all(
                values['product_id'] or not values['required']
                for values in component_values
            ) else 'blocked'
            preview_values.append({
                'name': self._option_key_label(option_key),
                'option_key': self._serialize_option_key(option_key),
                'status': status,
                'components': component_values,
            })
        return preview_values

    def _build_option_keys(self, component_lines):
        if not self.matching_attribute_ids:
            return [{}]

        best_key_size = 0
        option_keys = {}
        for component in component_lines.filtered(lambda line: line.match_mode != 'common'):
            for product in component.product_tmpl_id.product_variant_ids.filtered(lambda product: product.active):
                option_key = self._product_option_key(product, self.matching_attribute_ids)
                key_size = len(option_key)
                if not key_size:
                    continue
                if key_size > best_key_size:
                    best_key_size = key_size
                    option_keys = {}
                if key_size == best_key_size:
                    option_keys[self._serialize_option_key(option_key)] = option_key
        return list(option_keys.values()) or [{}]

    def _match_component_product(self, component, option_key):
        match_attributes = self._component_match_attributes(component)
        if component.match_mode == 'exact' and len(match_attributes) != len(self.matching_attribute_ids):
            return self.env['product.product'], _('This component does not contain all selected matching attributes.')

        target_key = {
            attribute_id: value_id
            for attribute_id, value_id in option_key.items()
            if attribute_id in match_attributes.ids
        }
        if len(target_key) != len(match_attributes):
            return self.env['product.product'], _('No value for one of the required matching attributes.')

        products = component.product_tmpl_id.product_variant_ids.filtered(lambda product: product.active)
        if not match_attributes:
            if len(products) == 1:
                return products, _('Common component.')
            return self.env['product.product'], _('Multiple variants found. Select the component product manually.')

        candidates = products.filtered(
            lambda product: self._product_option_key(product, match_attributes) == target_key
        )
        if len(candidates) == 1:
            return candidates, _('Matched automatically.')
        if candidates:
            return self.env['product.product'], _('Multiple matching variants found. Select manually.')
        return self.env['product.product'], _('No matching variant found.')

    def _component_match_attributes(self, component):
        if component.match_mode == 'common':
            return self.env['product.attribute']
        if component.match_mode == 'exact':
            return self.matching_attribute_ids
        component_attributes = component.product_tmpl_id.attribute_line_ids.attribute_id
        return self.matching_attribute_ids & component_attributes

    def _product_option_key(self, product, attributes):
        key = {}
        for value in product.product_template_attribute_value_ids:
            if value.attribute_id in attributes:
                key[value.attribute_id.id] = value.product_attribute_value_id.id
        return key

    def _option_key_label(self, option_key):
        if not option_key:
            return _('Default')
        labels = []
        value_model = self.env['product.attribute.value']
        for attribute in self.matching_attribute_ids.sorted(lambda attr: (attr.sequence, attr.id)):
            value_id = option_key.get(attribute.id)
            if value_id:
                labels.append(value_model.browse(value_id).display_name)
        return ' / '.join(labels) or _('Default')

    def _combo_choice_name(self):
        if not self.matching_attribute_ids:
            return _('Set Option')
        return ' / '.join(
            self.matching_attribute_ids.sorted(lambda attr: (attr.sequence, attr.id)).mapped('name')
        )

    def _serialize_option_key(self, option_key):
        return json.dumps(option_key, sort_keys=True)

    def _action_reload(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'views': [(False, 'form')],
            'view_mode': 'form',
            'target': 'new',
        }


class CcTextileSetBuildComponentWizard(models.TransientModel):
    _name = 'cc.textile.set.build.component.wizard'
    _description = 'Build Textile Set Component'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    wizard_id = fields.Many2one(
        'cc.textile.set.build.wizard',
        required=True,
        ondelete='cascade',
    )
    role_name = fields.Char(required=True)
    product_tmpl_id = fields.Many2one(
        'product.template',
        required=True,
        domain=[('type', '!=', 'combo')],
    )
    match_mode = fields.Selection(
        [
            ('auto', 'Match Available Attributes'),
            ('exact', 'Require All Matching Attributes'),
            ('common', 'Common For All Options'),
        ],
        required=True,
        default='auto',
    )
    quantity = fields.Float(default=1.0, required=True)
    required = fields.Boolean(default=True)

    @api.constrains('quantity')
    def _check_quantity(self):
        for component in self:
            if component.quantity <= 0:
                raise ValidationError(_('Component quantity must be greater than zero.'))


class CcTextileSetBuildOptionWizard(models.TransientModel):
    _name = 'cc.textile.set.build.option.wizard'
    _description = 'Build Textile Set Option Preview'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    wizard_id = fields.Many2one(
        'cc.textile.set.build.wizard',
        required=True,
        ondelete='cascade',
    )
    include = fields.Boolean(default=True)
    name = fields.Char(required=True)
    extra_price = fields.Float(
        string='Extra Price',
        help='Surcharge added on top of the set sales price when this option is selected.',
    )
    final_price = fields.Float(
        string='Final Price',
        compute='_compute_final_price',
        help='Set sales price plus this option extra price.',
    )
    option_key = fields.Char(readonly=True)
    component_line_ids = fields.One2many(
        'cc.textile.set.build.option.component.wizard',
        'option_line_id',
        string='Components',
    )
    component_summary = fields.Text(compute='_compute_status_fields')
    status = fields.Selection(
        [('ready', 'Ready'), ('blocked', 'Needs Review')],
        compute='_compute_status_fields',
    )
    status_message = fields.Char(compute='_compute_status_fields')

    @api.depends('wizard_id.set_price', 'extra_price')
    def _compute_final_price(self):
        for option in self:
            option.final_price = option.wizard_id.set_price + option.extra_price

    @api.depends('component_line_ids.product_id', 'component_line_ids.required', 'component_line_ids.role_name')
    def _compute_status_fields(self):
        for option in self:
            missing_components = option.component_line_ids.filtered(
                lambda component: component.required and not component.product_id
            )
            option.status = 'blocked' if missing_components else 'ready'
            option.status_message = (
                _('Missing: %s', ', '.join(missing_components.mapped('role_name')))
                if missing_components
                else _('Ready')
            )
            option.component_summary = '\n'.join(
                '%s: %s' % (
                    component.role_name,
                    component.product_id.display_name if component.product_id else component.match_note,
                )
                for component in option.component_line_ids.sorted('sequence')
            )


class CcTextileSetBuildOptionComponentWizard(models.TransientModel):
    _name = 'cc.textile.set.build.option.component.wizard'
    _description = 'Build Textile Set Option Component Preview'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    option_line_id = fields.Many2one(
        'cc.textile.set.build.option.wizard',
        required=True,
        ondelete='cascade',
    )
    wizard_component_id = fields.Many2one('cc.textile.set.build.component.wizard', readonly=True)
    role_name = fields.Char(required=True)
    product_tmpl_id = fields.Many2one(
        'product.template',
        required=True,
        domain=[('type', '!=', 'combo')],
    )
    product_id = fields.Many2one(
        'product.product',
        string='Component Product',
        domain="[('product_tmpl_id', '=', product_tmpl_id), ('type', '!=', 'combo')]",
    )
    quantity = fields.Float(default=1.0, required=True)
    required = fields.Boolean(default=True)
    match_note = fields.Char(readonly=True)

    @api.constrains('quantity')
    def _check_quantity(self):
        for component in self:
            if component.quantity <= 0:
                raise ValidationError(_('Component quantity must be greater than zero.'))
