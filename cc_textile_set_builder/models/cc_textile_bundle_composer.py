from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class CcTextileBundleComposer(models.TransientModel):
    """Backend for the top-down bundle composer OWL screen.

    Holds no persistent state -- it only exposes RPC helpers that the single-page
    builder calls to load pickers, search/resolve products and create the whole
    Bundle -> Sets -> garment-variant kit chain in one atomic step. All creation
    and validation lives here (server side); the OWL screen only collects input.

    Garments, colours and sizes can each be picked by id (existing) or by name
    (created on save). The same garment name used across several sets/sizes always
    resolves to ONE product -- the colour/size combinations are added as variants.
    """

    _name = 'cc.textile.bundle.composer'
    _description = 'Textile Bundle Composer'

    name = fields.Char(default='Bundle Composer')

    # ------------------------------------------------------------------
    # Axis attributes (Colour + Size only)
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_axis_attributes(self):
        """Return the canonical (colour, size) ``product.attribute`` records (may be empty)."""
        Attribute = self.env['product.attribute']
        colour = Attribute.search([('display_type', '=', 'color')], limit=1)
        if not colour:
            colour = Attribute.search(
                ['|', ('name', '=ilike', 'colour'), ('name', '=ilike', 'color')], limit=1
            )
        size = Attribute.search([('name', '=ilike', 'size')], limit=1)
        return colour, size

    @api.model
    def _cc_textile_get_or_create_axis_attributes(self):
        """Same as :meth:`_cc_textile_axis_attributes` but creates them when missing."""
        Attribute = self.env['product.attribute']
        colour, size = self._cc_textile_axis_attributes()
        if not colour:
            colour = Attribute.create({
                'name': 'Colour', 'display_type': 'color', 'create_variant': 'always',
            })
        if not size:
            size = Attribute.create({'name': 'Size', 'create_variant': 'always'})
        return colour, size

    @api.model
    def _cc_textile_attribute_payload(self, attribute):
        if not attribute:
            return False
        return {
            'id': attribute.id,
            'name': attribute.name,
            'values': [
                {'id': value.id, 'name': value.name, 'html_color': value.html_color or ''}
                for value in attribute.value_ids.sorted(lambda v: (v.sequence, v.id))
            ],
        }

    # ------------------------------------------------------------------
    # Load / search
    # ------------------------------------------------------------------
    @api.model
    def composer_load(self):
        colour, size = self._cc_textile_axis_attributes()
        bundle_categ = self.env.ref(
            'cc_textile_set_builder.cc_textile_bundle_product_category', raise_if_not_found=False
        )
        bundle_public = self.env.ref(
            'cc_textile_set_builder.cc_textile_bundle_public_category', raise_if_not_found=False
        )
        return {
            'colour_attribute': self._cc_textile_attribute_payload(colour),
            'size_attribute': self._cc_textile_attribute_payload(size),
            'default_roles': ['Kurti', 'Bottom', 'Dupatta'],
            'bundle_category': (
                {'id': bundle_categ.id, 'name': bundle_categ.display_name} if bundle_categ else False
            ),
            'public_categ_ids': bundle_public.ids if bundle_public else [],
            'currency_symbol': self.env.company.currency_id.symbol or '',
            'customer_types': self._cc_textile_composer_customer_types(),
        }

    @api.model
    def _cc_textile_composer_customer_types(self):
        """Active customer types the composer should price for.

        Base returns nothing; ``cc_textile_set_customer_type_pricing`` overrides
        this to expose the customer types that own a pricelist. Each entry is a
        JSON-friendly dict ``{'id', 'name', 'currency_symbol'}``.
        """
        return []

    @api.model
    def _cc_textile_garment_payload(self, templates):
        colour, size = self._cc_textile_axis_attributes()
        payload = []
        for template in templates:
            colour_line = template.attribute_line_ids.filtered(lambda l: l.attribute_id == colour)[:1]
            size_line = template.attribute_line_ids.filtered(lambda l: l.attribute_id == size)[:1]
            payload.append({
                'id': template.id,
                'name': template.display_name,
                'list_price': template.list_price,
                'colour_value_ids': colour_line.value_ids.ids,
                'size_value_ids': size_line.value_ids.ids,
            })
        return payload

    @api.model
    def composer_search_garments(self, query=None, limit=20):
        domain = [
            ('type', '!=', 'combo'),
            ('sale_ok', '=', True),
            ('cc_textile_bundle_id', '=', False),
            ('cc_textile_set_id', '=', False),
            ('cc_textile_set_option_id', '=', False),
        ]
        if query:
            domain += ['|', ('name', 'ilike', query), ('default_code', 'ilike', query)]
        templates = self.env['product.template'].search(domain, limit=limit, order='name')
        return self._cc_textile_garment_payload(templates)

    @api.model
    def composer_search_sets(self, query=None, limit=20):
        domain = [('kind', '=', 'set'), ('product_id', '!=', False)]
        if query:
            domain += ['|', ('name', 'ilike', query), ('code', 'ilike', query)]
        sets = self.env['cc.textile.bundle'].search(domain, limit=limit)
        return [
            {
                'id': textile_set.id,
                'name': textile_set.display_name,
                'code': textile_set.code,
                'price': textile_set.list_price,
                'product_id': textile_set.product_id.id,
                'sellable_qty': textile_set.sellable_qty,
                'ct_prices': self._cc_textile_composer_set_ct_prices(textile_set),
                'components': [
                    {'name': line.product_id.display_name, 'quantity': line.quantity}
                    for line in textile_set.line_ids.sorted('sequence')
                ],
            }
            for textile_set in sets
        ]

    @api.model
    def _cc_textile_composer_set_ct_prices(self, textile_set):
        """Per-customer-type price of an existing set, keyed by customer type id.

        Used to seed the bundle roll-up when an existing set is added. Base has
        no customer types, so it returns an empty mapping;
        ``cc_textile_set_customer_type_pricing`` fills it from the set product's
        effective pricelist prices.
        """
        return {}

    # ------------------------------------------------------------------
    # Attribute value + garment resolution (by id or by name)
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_resolve_value(self, attribute, value_id=None, value_name=None, create=False):
        Value = self.env['product.attribute.value']
        if value_id:
            return Value.browse(value_id).exists()
        name = (value_name or '').strip()
        if not name or not attribute:
            return Value
        value = attribute.value_ids.filtered(lambda v: v.name.lower() == name.lower())[:1]
        if value or not create:
            return value
        return Value.create({'attribute_id': attribute.id, 'name': name})

    @api.model
    def _cc_textile_role_category(self, role_name):
        name = (role_name or '').strip()
        if not name:
            return self.env['product.category']
        Category = self.env['product.category']
        category = Category.search([('name', '=', name)], limit=1)
        return category or Category.create({'name': name})

    @api.model
    def _cc_textile_get_or_create_garment(self, tmpl_id=None, name=None, role=None, price=0.0, cache=None):
        Template = self.env['product.template']
        if tmpl_id:
            return Template.browse(tmpl_id).exists()
        name = (name or '').strip()
        if not name:
            return Template
        key = name.lower()
        if cache is not None and key in cache:
            return cache[key]
        template = Template.search([
            ('name', '=', name),
            ('cc_textile_bundle_id', '=', False),
            ('cc_textile_set_id', '=', False),
            ('cc_textile_set_option_id', '=', False),
        ], limit=1)
        if not template:
            values = {
                'name': name,
                'type': 'consu',
                'is_storable': True,
                'sale_ok': True,
                'list_price': price or 0.0,
            }
            category = self._cc_textile_role_category(role)
            if category:
                values['categ_id'] = category.id
            template = Template.with_context(skip_cc_textile_auto_barcode=True).create(values)
        if cache is not None:
            cache[key] = template
        return template

    @api.model
    def _cc_textile_find_variant_by_values(self, template, colour_value, size_value):
        target_ids = set((colour_value | size_value).ids)
        variants = template.product_variant_ids
        if not target_ids:
            return variants if len(variants) == 1 else self.env['product.product']
        for variant in variants:
            value_ids = set(
                variant.product_template_attribute_value_ids.product_attribute_value_id.ids
            )
            if target_ids <= value_ids:
                return variant
        return self.env['product.product']

    @api.model
    def _cc_textile_ensure_attribute_value(self, template, value):
        attribute = value.attribute_id
        line = template.attribute_line_ids.filtered(lambda l: l.attribute_id == attribute)[:1]
        if line:
            if value not in line.value_ids:
                line.write({'value_ids': [Command.link(value.id)]})
        else:
            self.env['product.template.attribute.line'].create({
                'product_tmpl_id': template.id,
                'attribute_id': attribute.id,
                'value_ids': [Command.set(value.ids)],
            })

    @api.model
    def _cc_textile_resolve_or_create_variant(self, template, colour_value, size_value):
        for value in (colour_value, size_value):
            if value:
                self._cc_textile_ensure_attribute_value(template, value)
        if colour_value or size_value:
            template._create_variant_ids()
        variant = self._cc_textile_find_variant_by_values(template, colour_value, size_value)
        if not variant:
            raise UserError(_(
                'Could not resolve a variant for "%(garment)s" with the chosen colour/size.',
                garment=template.display_name,
            ))
        return variant

    # ------------------------------------------------------------------
    # Live preview for the screen
    # ------------------------------------------------------------------
    @api.model
    def composer_resolve_variant(self, garment_tmpl_id=None, garment_name=None,
                                 colour_value_id=None, colour_name=None,
                                 size_value_id=None, size_name=None):
        Template = self.env['product.template']
        template = Template
        if garment_tmpl_id:
            template = Template.browse(garment_tmpl_id).exists()
        elif (garment_name or '').strip():
            template = Template.search([
                ('name', '=', garment_name.strip()),
                ('cc_textile_bundle_id', '=', False),
                ('cc_textile_set_id', '=', False),
                ('cc_textile_set_option_id', '=', False),
            ], limit=1)
        if not template:
            if not (garment_name or '').strip():
                return {'status': 'empty', 'label': ''}
            return {'status': 'new_garment', 'label': _('New garment — will be created')}

        colour_attr, size_attr = self._cc_textile_axis_attributes()
        colour_value = self._cc_textile_resolve_value(colour_attr, colour_value_id, colour_name)
        size_value = self._cc_textile_resolve_value(size_attr, size_value_id, size_name)
        colour_missing = bool((colour_name or '').strip()) and not colour_value
        size_missing = bool((size_name or '').strip()) and not size_value
        variant = self._cc_textile_find_variant_by_values(template, colour_value, size_value)
        if variant and not colour_missing and not size_missing:
            return {
                'status': 'exists',
                'variant_id': variant.id,
                'label': variant.display_name,
                'on_hand': variant.qty_available,
            }
        return {
            'status': 'new_variant',
            'label': _('New variant — will be added to %s', template.display_name),
        }

    # ------------------------------------------------------------------
    # Inventory
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_default_stock_location(self):
        warehouse = self.env['stock.warehouse'].search(
            [('company_id', '=', self.env.company.id)], limit=1
        )
        if warehouse:
            return warehouse.lot_stock_id
        return self.env['stock.location'].search(
            [('usage', '=', 'internal'), ('company_id', 'in', [False, self.env.company.id])],
            limit=1,
        )

    @api.model
    def _cc_textile_apply_stock(self, qty_by_variant):
        if not qty_by_variant:
            return
        location = self._cc_textile_default_stock_location()
        if not location:
            raise UserError(_('No internal stock location found to apply on-hand quantities.'))
        Quant = self.env['stock.quant'].with_context(inventory_mode=True)
        for variant_id, qty in qty_by_variant.items():
            Quant.create({
                'product_id': variant_id,
                'location_id': location.id,
                'inventory_quantity_auto_apply': qty,
            })

    # ------------------------------------------------------------------
    # Create
    # ------------------------------------------------------------------
    @api.model
    def composer_create(self, payload):
        """Create the whole Bundle -> Sets -> pieces chain, then price it.

        Creation (``_cc_textile_composer_build``) and pricing
        (``_cc_textile_composer_after_create``) are separate steps so that
        ``cc_textile_set_customer_type_pricing`` can layer per-customer-type
        pricelist rules on top without re-implementing the build.
        """
        build_result = self._cc_textile_composer_build(payload or {})
        self._cc_textile_composer_after_create(build_result, payload or {})

        bundle = build_result['bundle']
        return {
            'type': 'ir.actions.act_window',
            'name': bundle.product_tmpl_id.display_name,
            'res_model': 'product.template',
            'res_id': bundle.product_tmpl_id.id,
            'view_mode': 'form',
            'views': [[False, 'form']],
        }

    @api.model
    def _cc_textile_composer_build(self, payload):
        """Build the kit chain and return a structured map of what was created.

        Returns ``{'bundle': <bundle>, 'sets': [{'payload', 'set_bundle',
        'components': [{'payload', 'variant'}]}]}``. ``components`` is empty for
        existing-set rows. The map lets the pricing hook correlate each payload
        level (piece / set / bundle) with the created product it must price.
        """
        bundle_name = (payload.get('bundle_name') or '').strip()
        if not bundle_name:
            raise UserError(_('Enter a bundle name.'))
        sets = payload.get('sets') or []
        if not sets:
            raise UserError(_('Add at least one set to the bundle.'))

        Bundle = self.env['cc.textile.bundle']
        company = self.env.company
        colour_attr, size_attr = self._cc_textile_get_or_create_axis_attributes()
        set_category = self.env.ref(
            'cc_textile_set_builder.cc_textile_set_product_category', raise_if_not_found=False
        )
        bundle_category = self.env['product.category'].browse(payload.get('category_id')).exists()
        if not bundle_category:
            bundle_category = self.env.ref(
                'cc_textile_set_builder.cc_textile_bundle_product_category', raise_if_not_found=False
            )
        public_categs = self.env['product.public.category'].browse(
            payload.get('public_categ_ids') or []
        ).exists()

        qty_by_variant = {}
        garment_cache = {}
        new_sets = Bundle
        set_kit_lines = []
        set_results = []
        sequence = 10

        for set_data in sets:
            component_results = []
            if (set_data.get('mode') or 'new') == 'existing':
                set_bundle = Bundle.browse(set_data.get('existing_set_id')).exists()
                if not set_bundle or set_bundle.kind != 'set' or not set_bundle.product_id:
                    raise UserError(_('Select a valid existing set for every "existing" row.'))
                kit_product = set_bundle.product_id
            else:
                set_name = (set_data.get('set_name') or '').strip()
                if not set_name:
                    raise UserError(_('Enter a name for every new set.'))
                components = set_data.get('components') or []
                if not components:
                    raise UserError(_('Add at least one garment to set "%s".', set_name))

                component_lines = []
                comp_sequence = 10
                for component in components:
                    template = self._cc_textile_get_or_create_garment(
                        tmpl_id=component.get('garment_tmpl_id'),
                        name=component.get('garment_name'),
                        role=component.get('role_name'),
                        price=component.get('price') or 0.0,
                        cache=garment_cache,
                    )
                    if not template:
                        raise UserError(_(
                            'Select or name a garment for every component of set "%s".', set_name
                        ))
                    colour_value = self._cc_textile_resolve_value(
                        colour_attr, component.get('colour_value_id'),
                        component.get('colour_name'), create=True,
                    )
                    size_value = self._cc_textile_resolve_value(
                        size_attr, component.get('size_value_id'),
                        component.get('size_name'), create=True,
                    )
                    variant = self._cc_textile_resolve_or_create_variant(
                        template, colour_value, size_value
                    )
                    quantity = component.get('quantity') or 1.0
                    component_lines.append({
                        'product_id': variant.id,
                        'quantity': quantity,
                        'sequence': comp_sequence,
                    })
                    component_results.append({'payload': component, 'variant': variant})
                    comp_sequence += 10

                    on_hand = component.get('on_hand_qty')
                    if on_hand not in (None, '', False):
                        on_hand = float(on_hand)
                        qty_by_variant[variant.id] = max(
                            qty_by_variant.get(variant.id, on_hand), on_hand
                        )

                set_bundle = Bundle._cc_textile_create_kit(
                    name=set_name,
                    price=set_data.get('set_price') or 0.0,
                    lines=component_lines,
                    kind='set',
                    categ=set_category,
                    publish=False,
                    company=company,
                    assign_barcode=False,
                )
                new_sets |= set_bundle
                kit_product = set_bundle.product_id

            set_results.append({
                'payload': set_data,
                'set_bundle': set_bundle,
                'components': component_results,
            })
            set_kit_lines.append({
                'product_id': kit_product.id,
                'quantity': set_data.get('quantity') or 1.0,
                'sequence': sequence,
            })
            sequence += 10

        # Apply on-hand once per unique garment variant.
        self._cc_textile_apply_stock(qty_by_variant)

        bundle = Bundle._cc_textile_create_kit(
            name=bundle_name,
            price=payload.get('bundle_price') or 0.0,
            lines=set_kit_lines,
            kind='bundle',
            categ=bundle_category,
            public_categs=public_categs,
            publish=bool(payload.get('publish')),
            company=company,
            assign_barcode=False,
        )

        products = bundle.product_id | new_sets.mapped('product_id')
        products._cc_textile_assign_missing_barcodes()

        return {'bundle': bundle, 'sets': set_results}

    @api.model
    def _cc_textile_composer_after_create(self, build_result, payload):
        """Post-creation hook. No-op in the base module.

        ``cc_textile_set_customer_type_pricing`` overrides this to write managed
        customer-type pricelist rules for the bundle, its new sets and their
        garment variants using the ``*_ct_prices`` entries in ``payload``.
        """
        return
