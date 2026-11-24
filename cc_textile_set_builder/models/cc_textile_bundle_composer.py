from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tools import float_compare

from .cc_textile_bundle import cc_textile_extract_design_no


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
    # Anchor for the per-user "last used stock location" ir.default. Never set
    # on records -- the composer is stateless; only the ir.default machinery
    # needs a real field to attach the remembered value to.
    location_id = fields.Many2one('stock.location', string='Stock Location')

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
    def composer_load(self, options=None):
        options = options or {}
        colour, size = self._cc_textile_axis_attributes()
        bundle_categ = self.env.ref(
            'cc_textile_set_builder.cc_textile_bundle_product_category', raise_if_not_found=False
        )
        bundle_public = self.env.ref(
            'cc_textile_set_builder.cc_textile_bundle_public_category', raise_if_not_found=False
        )
        warehouses, locations = self._cc_textile_composer_location_data()
        result = {
            'colour_attribute': self._cc_textile_attribute_payload(colour),
            'size_attribute': self._cc_textile_attribute_payload(size),
            'default_roles': ['Kurti', 'Bottom', 'Dupatta'],
            'bundle_category': (
                {'id': bundle_categ.id, 'name': bundle_categ.display_name} if bundle_categ else False
            ),
            'public_categ_ids': bundle_public.ids if bundle_public else [],
            'currency_symbol': self.env.company.currency_id.symbol or '',
            'customer_types': self._cc_textile_composer_customer_types(),
            'templates': self.env['cc.textile.bundle.template']._cc_textile_composer_payload(),
            'warehouses': warehouses,
            'locations': locations,
            'default_location_id': self._cc_textile_composer_default_location_id(),
            'draft': False,
            'edit': False,
        }
        if options.get('draft_id'):
            draft = self.env['cc.textile.bundle.composer.draft'].browse(
                options['draft_id']
            ).exists()
            if draft:
                result['draft'] = {'id': draft.id, 'name': draft.name, 'payload': draft.payload}
        if options.get('bundle_id'):
            result['edit'] = self._cc_textile_composer_edit_state_payload(options['bundle_id'])
        if options.get('copy_from_bundle_id'):
            result['copy'] = self._cc_textile_composer_copy_state(
                options['copy_from_bundle_id']
            )
        return result

    @api.model
    def _cc_textile_composer_copy_state(self, bundle_id):
        """Create-mode state cloned from an existing bundle (no variants, no stock)."""
        state = self._cc_textile_composer_edit_state_payload(bundle_id)
        if not state:
            return False
        state.pop('bundle_id', None)
        for set_row in state.get('sets') or []:
            set_row.update({'mode': 'new', 'set_bundle_id': False, 'shared_count': 0})
            for component in set_row.get('components') or []:
                component.update({
                    'variant_id': False,
                    'on_hand_qty': '',
                    'available_at_location': 0,
                })
        return state

    @api.model
    def _cc_textile_composer_edit_state_payload(self, bundle_id):
        """Reconstructed composer state for editing an existing bundle.

        Base returns ``False`` (create-only); the edit extension implements it.
        """
        return False

    # ------------------------------------------------------------------
    # Stock locations
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_composer_location_data(self):
        """Warehouses and internal locations for the location cascade.

        Locations carry ``parent_id`` so the client builds the warehouse ->
        godown -> rack drill-down itself (same payload idea as the tablet
        internal-transfer bootstrap). The drill-down starts at the warehouse's
        view location, so a godown created next to WH/Stock is offered too.
        """
        company = self.env.company
        warehouses = self.env['stock.warehouse'].search([('company_id', '=', company.id)])
        locations = self.env['stock.location'].search(
            [('usage', '=', 'internal'), ('company_id', 'in', [False, company.id])],
            order='complete_name',
        )
        return (
            [
                {'id': warehouse.id, 'name': warehouse.name,
                 'lot_stock_id': warehouse.lot_stock_id.id,
                 'view_location_id': warehouse.view_location_id.id}
                for warehouse in warehouses
            ],
            [
                {
                    'id': location.id,
                    'name': location.name,
                    'complete_name': location.complete_name,
                    'parent_id': location.location_id.id,
                    'warehouse_id': location.warehouse_id.id,
                }
                for location in locations
            ],
        )

    @api.model
    def _cc_textile_composer_default_location_id(self):
        location_id = self.env['ir.default']._get(
            'cc.textile.bundle.composer', 'location_id', user_id=True, company_id=True,
        )
        if location_id:
            location = self.env['stock.location'].browse(location_id).exists()
            if location and location.usage == 'internal':
                return location.id
        location = self._cc_textile_default_stock_location()
        return location.id if location else False

    @api.model
    def _cc_textile_composer_remember_location(self, location):
        if location:
            self.env['ir.default'].sudo().set(
                'cc.textile.bundle.composer', 'location_id', location.id,
                user_id=self.env.uid, company_id=self.env.company.id,
            )

    @api.model
    def _cc_textile_composer_resolve_location(self, location_id):
        """Validate a client-chosen location; fall back to the default one."""
        if location_id:
            location = self.env['stock.location'].browse(location_id).exists()
            if not location or location.usage != 'internal':
                raise UserError(_('The chosen stock location is not an internal location.'))
            return location
        return self._cc_textile_default_stock_location()

    @api.model
    def composer_stock_at_location(self, variant_ids, location_id):
        """Per-variant quantity at the EXACT location (children excluded).

        ``qty_available`` with a location context sums child sub-locations,
        which would misreport rack-level stock -- so read the quants directly.
        """
        variant_ids = [vid for vid in (variant_ids or []) if vid]
        result = {vid: {'qty': 0.0, 'available': 0.0} for vid in variant_ids}
        if not variant_ids or not location_id:
            return result
        quants = self.env['stock.quant'].search([
            ('product_id', 'in', variant_ids),
            ('location_id', '=', location_id),
        ])
        for quant in quants:
            entry = result[quant.product_id.id]
            entry['qty'] += quant.quantity
            entry['available'] += quant.quantity - quant.reserved_quantity
        return result

    @api.model
    def composer_location_summary(self, location_id):
        if not location_id:
            return {'product_count': 0, 'total_qty': 0.0}
        [(product_count, total_qty)] = self.env['stock.quant']._read_group(
            [('location_id', '=', location_id), ('quantity', '!=', 0)],
            aggregates=['product_id:count_distinct', 'quantity:sum'],
        )
        return {'product_count': product_count or 0, 'total_qty': total_qty or 0.0}

    # ------------------------------------------------------------------
    # Vendors / templates / drafts
    # ------------------------------------------------------------------
    @api.model
    def composer_search_vendors(self, query=None, limit=20):
        domain = ['|', ('supplier_rank', '>', 0), ('is_company', '=', True)]
        if query:
            domain += [('name', 'ilike', query)]
        vendors = self.env['res.partner'].search(domain, limit=limit, order='supplier_rank desc, name')
        return [{'id': vendor.id, 'name': vendor.display_name} for vendor in vendors]

    @api.model
    def composer_save_template(self, name, lines):
        name = (name or '').strip()
        if not name:
            raise UserError(_('Enter a name for the template.'))
        if not lines:
            raise UserError(_('Add at least one role line before saving a template.'))
        Template = self.env['cc.textile.bundle.template']
        if Template.with_context(active_test=False).search_count([
            ('name', '=ilike', name),
            ('company_id', 'in', [False, self.env.company.id]),
        ]):
            raise UserError(_('A set template named "%s" already exists.', name))
        line_commands = []
        for sequence, line in enumerate(lines, start=1):
            category = self.env['product.category'].browse(
                line.get('role_categ_id') or 0
            ).exists()
            if not category:
                category = self._cc_textile_role_category(line.get('role_name'))
            if not category:
                raise UserError(_('Every template line needs a role (product category).'))
            line_commands.append(Command.create({
                'sequence': sequence * 10,
                'role_categ_id': category.id,
                'label': (line.get('role_name') or '').strip() or category.name,
                'default_qty': line.get('default_qty') or 1.0,
            }))
        template = Template.create({'name': name, 'line_ids': line_commands})
        return Template._cc_textile_composer_payload(template)[0]

    @api.model
    def composer_draft_save(self, payload, draft_id=None, name=None):
        Draft = self.env['cc.textile.bundle.composer.draft']
        name = (name or '').strip() or (
            (payload or {}).get('bundle', {}).get('name') or ''
        ).strip() or _('Untitled bundle draft')
        location = self.env['stock.location'].browse(
            (payload or {}).get('locationId') or 0
        ).exists()
        self._cc_textile_composer_remember_location(location)
        if draft_id:
            draft = Draft.browse(draft_id).exists()
            if draft:
                draft.write({'name': name, 'payload': payload})
                return {'draft_id': draft.id, 'name': draft.name}
        draft = Draft.create({'name': name, 'payload': payload})
        return {'draft_id': draft.id, 'name': draft.name}

    @api.model
    def composer_draft_delete(self, draft_id):
        self.env['cc.textile.bundle.composer.draft'].browse(draft_id).exists().unlink()
        return True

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
                'standard_price': template.standard_price,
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
    def _cc_textile_role_public_category(self, role_name, cache=None):
        """Top-level website category named after a garment role.

        Pieces browse by what they are — Kurti, Bottom, Dupatta — so the role
        category sits at the root, not under Bundles/Sets.
        """
        return self.env['cc.textile.bundle']._cc_textile_get_or_create_public_category(
            role_name, parent=None, cache=cache,
        )

    @api.model
    def _cc_textile_kit_public_categs(self, template, root, cache=None):
        """Website categories for one kit: its root plus its template child."""
        Category = self.env['product.public.category']
        categories = root or Category
        if template and root:
            categories |= self.env['cc.textile.bundle']._cc_textile_get_or_create_public_category(
                template.name, parent=root, cache=cache,
            )
        return categories

    @api.model
    def _cc_textile_composer_bundle_public_categs(self, ctx):
        """Bundles root + one child per distinct template used by its sets."""
        root = ctx['bundle_public_root']
        categories = root or self.env['product.public.category']
        for template in ctx['templates_used']:
            categories |= self._cc_textile_kit_public_categs(
                template, root, cache=ctx['public_categ_cache'],
            )
        return categories

    @api.model
    def _cc_textile_composer_public_roots(self, ctx):
        """The two roots whose children this module owns and may refresh."""
        if 'public_roots' not in ctx:
            roots = self.env['product.public.category']
            for key in ('bundle_public_root', 'set_public_root'):
                if ctx.get(key):
                    roots |= ctx[key]
            ctx['public_roots'] = roots
        return ctx['public_roots']

    @api.model
    def _cc_textile_composer_template_names(self, ctx):
        """Lower-cased names of every bundle template, cached on the build ctx."""
        if 'template_names' not in ctx:
            ctx['template_names'] = {
                (name or '').strip().lower()
                for name in self.env['cc.textile.bundle.template']
                .with_context(active_test=False).search([]).mapped('name')
            }
        return ctx['template_names']

    @api.model
    def _cc_textile_composer_apply_public_categs(self, template, derived, ctx):
        """Refresh the derived website categories on a kit, keep the manual ones.

        A category counts as ours to replace only if it is a child of the
        Bundles/Sets root *and* named after a bundle template -- exactly what
        this module creates. Anything else survives untouched, including a
        hand-made child of Bundles such as "Bundles / 3 Pcs", which the plain
        "child of a root" rule would have stripped.
        """
        if not template or not derived:
            return
        roots = self._cc_textile_composer_public_roots(ctx)
        names = self._cc_textile_composer_template_names(ctx)
        stale = template.public_categ_ids.filtered(
            lambda categ: categ.parent_id
            and categ.parent_id in roots
            and (categ.name or '').strip().lower() in names
        )
        target = (template.public_categ_ids - stale) | derived
        if set(template.public_categ_ids.ids) != set(target.ids):
            template.public_categ_ids = [Command.set(target.ids)]

    @api.model
    def _cc_textile_get_or_create_garment(self, tmpl_id=None, name=None, role=None, price=0.0,
                                          cache=None, public_categ_cache=None):
        Template = self.env['product.template']
        # The role category is add-only: a garment picked by hand keeps whatever
        # website categories it already had, it just also gains its role.
        role_public = self._cc_textile_role_public_category(role, cache=public_categ_cache)
        if tmpl_id:
            template = Template.browse(tmpl_id).exists()
            if template and role_public and role_public not in template.public_categ_ids:
                template.public_categ_ids = [Command.link(role_public.id)]
            return template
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
            if role_public:
                values['public_categ_ids'] = [Command.set(role_public.ids)]
                # Categorised, but not on the shop: see the note in
                # ``_cc_textile_create_kit`` about product_barcodelookup.
                if 'is_published' in Template._fields:
                    values['is_published'] = False
            template = Template.with_context(skip_cc_textile_auto_barcode=True).create(values)
        elif role_public and role_public not in template.public_categ_ids:
            template.public_categ_ids = [Command.link(role_public.id)]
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
                                 size_value_id=None, size_name=None, location_id=None):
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
            at_location = self.composer_stock_at_location(
                [variant.id], location_id
            )[variant.id] if location_id else {'qty': 0.0, 'available': 0.0}
            return {
                'status': 'exists',
                'variant_id': variant.id,
                'label': variant.display_name,
                'on_hand': variant.qty_available,
                'qty_at_location': at_location['qty'],
                'available_at_location': at_location['available'],
                'cost_price': variant.standard_price,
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
    def _cc_textile_apply_stock(self, qty_by_variant, location=None):
        if not qty_by_variant:
            return
        location = location or self._cc_textile_default_stock_location()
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

        Creation (``_cc_textile_composer_build``), costing/stock
        (``_cc_textile_composer_apply_costs`` / ``_apply_inventory``) and
        pricing (``_cc_textile_composer_after_create``) are separate steps so
        that ``cc_textile_set_customer_type_pricing`` can layer
        per-customer-type pricelist rules on top without re-implementing the
        build, and the purchase extension can swap the plain inventory
        adjustment for a received purchase order.
        """
        # Sizes are refreshed once at the end, not by every line written.
        self = self.with_context(cc_textile_skip_size_refresh=True)
        payload = payload or {}
        self._cc_textile_composer_check_required(payload)
        build_result = self._cc_textile_composer_build(payload)
        self._cc_textile_composer_apply_costs(build_result)
        self._cc_textile_composer_apply_inventory(build_result, payload)
        self._cc_textile_composer_after_create(build_result, payload)
        self._cc_textile_composer_finalize(build_result, payload)

        bundle = build_result['bundle']
        (bundle | bundle.member_set_ids)._cc_textile_after_kit_change()
        return {
            'type': 'ir.actions.act_window',
            'name': bundle.product_tmpl_id.display_name,
            'res_model': 'product.template',
            'res_id': bundle.product_tmpl_id.id,
            'view_mode': 'form',
            'views': [[False, 'form']],
        }

    @api.model
    def _cc_textile_composer_check_required(self, payload):
        """Refuse a bundle without prices or sizes.

        Prices: the bundle, every built set and every garment Sale/Pc.
        Sizes: every garment row except dupattas (one-size) and, when editing,
        rows of an already-saved garment -- sizing those would make a new
        product. Picked existing sets keep their own data and are skipped.
        """
        missing_prices = []
        missing_sizes = []
        if (payload.get('bundle_price') or 0) <= 0:
            missing_prices.append(_('Bundle price'))
        for index, set_data in enumerate(payload.get('sets') or [], start=1):
            mode = set_data.get('mode') or 'new'
            if mode == 'existing':
                continue
            set_name = (set_data.get('set_name') or '').strip() or _('Set %s', index)
            if (set_data.get('set_price') or 0) <= 0:
                missing_prices.append(set_name)
            for component in set_data.get('components') or []:
                garment = (component.get('garment_name') or '').strip()
                label = garment or component.get('role_name') or _('a garment')
                if (component.get('price') or 0) <= 0 and label not in missing_prices:
                    missing_prices.append(label)
                kept = mode == 'edit' and component.get('variant_id')
                has_size = component.get('size_value_id') or (
                    component.get('size_name') or ''
                ).strip()
                if not (kept or has_size or self._cc_textile_is_dupatta_role(component)):
                    if label not in missing_sizes:
                        missing_sizes.append(label)
        problems = []
        if missing_prices:
            problems.append(_('Add a price for: %s.', ', '.join(missing_prices)))
        if missing_sizes:
            problems.append(_('Add a size for: %s.', ', '.join(missing_sizes)))
        if problems:
            raise UserError('\n'.join(problems))

    @api.model
    def _cc_textile_is_dupatta_role(self, component):
        return 'dupatta' in (component.get('role_name') or '').lower()

    @api.model
    def _cc_textile_composer_apply_costs(self, build_result):
        """Write the entered per-piece cost prices on the garment variants.

        Zero/absent costs are skipped so untouched rows never wipe an existing
        cost. ``standard_price`` drives both the profit figures on the screen
        and (with the purchase extension) the PO line price fallback.
        """
        cost_by_variant = build_result['stock_plan']['cost_by_variant']
        for variant_id, cost in cost_by_variant.items():
            self.env['product.product'].browse(variant_id).standard_price = cost

    @api.model
    def _cc_textile_composer_apply_inventory(self, build_result, payload):
        """Make the entered on-hand quantities real at the chosen location.

        Base applies a plain inventory adjustment; the purchase extension
        overrides this to route the quantities through a confirmed + received
        purchase order when the purchase toggle is on.
        """
        plan = build_result['stock_plan']
        if not plan.get('splits'):
            self._cc_textile_apply_stock(plan['qty_by_variant'], plan['location'])
            return
        for location, qty_by_variant in self._cc_textile_composer_split_quantities(
            build_result['bundle'], plan['qty_by_variant'], plan['location'], plan['splits']
        ):
            self._cc_textile_apply_stock(qty_by_variant, location)

    # ------------------------------------------------------------------
    # Splitting the stock over several locations
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_composer_resolve_splits(self, splits, main_location):
        """``[{'location_id', 'bundles'}]`` from the screen -> ``[(location, bundles)]``.

        Each row sends that many complete bundles to its location; the main
        location keeps everything else.
        """
        result = []
        seen = {main_location.id}
        for row in splits or []:
            bundles = float(row.get('bundles') or 0)
            if not row.get('location_id') and not bundles:
                continue
            location = self.env['stock.location'].browse(row.get('location_id') or 0).exists()
            if not location or location.usage != 'internal':
                raise UserError(_('Choose an internal stock location on every split row.'))
            if location.id in seen:
                raise UserError(_(
                    '%s is used twice. Each location can appear only once in the split.',
                    location.display_name,
                ))
            if bundles <= 0 or bundles != int(bundles):
                raise UserError(_(
                    'Enter a whole number of bundles for %s.', location.display_name,
                ))
            seen.add(location.id)
            result.append((location, int(bundles)))
        return result

    @api.model
    def _cc_textile_bundle_pieces_per_unit(self, bundle):
        """Garment pieces that make ONE bundle: ``{variant_id: qty}``, through
        every nested kit (bundle -> sets -> pieces)."""
        pieces = {}
        if not bundle.bom_id or not bundle.product_id:
            return pieces
        _boms, lines = bundle.bom_id.explode(bundle.product_id, 1.0)
        for line, data in lines:
            product = line.product_id
            pieces[product.id] = pieces.get(product.id, 0.0) + data['qty']
        return pieces

    @api.model
    def _cc_textile_composer_split_quantities(self, bundle, qty_by_variant, main_location, splits):
        """``[(location, {variant_id: qty})]``, main location first.

        Each split location gets exactly ``bundles x pieces-per-bundle`` of
        every piece; the main location keeps the rest, loose pieces included.
        """
        per_bundle = self._cc_textile_bundle_pieces_per_unit(bundle)
        remaining = dict(qty_by_variant)
        moved = []
        for location, bundles in splits:
            quantities = {}
            for variant_id, per_unit in per_bundle.items():
                needed = per_unit * bundles
                available = remaining.get(variant_id, 0.0)
                if float_compare(needed, available, precision_digits=4) > 0:
                    raise UserError(_(
                        'Not enough %(piece)s for %(bundles)s bundles in %(location)s: '
                        '%(needed)s needed, %(available)s left.',
                        piece=self.env['product.product'].browse(variant_id).display_name,
                        bundles=bundles,
                        location=location.display_name,
                        needed=needed,
                        available=available,
                    ))
                remaining[variant_id] = available - needed
                quantities[variant_id] = needed
            moved.append((location, quantities))
        main = {variant_id: qty for variant_id, qty in remaining.items() if qty}
        return [(main_location, main)] + moved

    @api.model
    def _cc_textile_composer_finalize(self, build_result, payload):
        """Post-create bookkeeping: close the source draft, remember the location."""
        plan = build_result['stock_plan']
        self._cc_textile_composer_remember_location(plan['location'])
        if payload.get('draft_id'):
            draft = self.env['cc.textile.bundle.composer.draft'].browse(
                payload['draft_id']
            ).exists()
            if draft:
                draft.write({'state': 'done', 'bundle_id': build_result['bundle'].id})

    @api.model
    def _cc_textile_composer_new_build_ctx(self, only_touched_stock=False):
        """Shared working context for building/updating the kit chain.

        ``only_touched_stock`` restricts the stock plan to rows the user
        actually edited (edit mode) instead of every row with a value.
        """
        colour_attr, size_attr = self._cc_textile_get_or_create_axis_attributes()
        return {
            'colour_attr': colour_attr,
            'size_attr': size_attr,
            'set_category': self.env.ref(
                'cc_textile_set_builder.cc_textile_set_product_category', raise_if_not_found=False
            ),
            # Website category roots. Every kit lands under one of these, with a
            # child named after the bundle template it was built from.
            'bundle_public_root': self.env.ref(
                'cc_textile_set_builder.cc_textile_bundle_public_category',
                raise_if_not_found=False,
            ),
            'set_public_root': self.env.ref(
                'cc_textile_set_builder.cc_textile_set_public_category',
                raise_if_not_found=False,
            ),
            # (name, parent_id) -> category, so a 12-set bundle searches once
            # per distinct category instead of once per set.
            'public_categ_cache': {},
            # Templates seen across the set rows; the bundle gets one website
            # child category per distinct entry.
            'templates_used': self.env['cc.textile.bundle.template'],
            'company': self.env.company,
            'garment_cache': {},
            'qty_by_variant': {},
            'cost_by_variant': {},
            'only_touched_stock': only_touched_stock,
        }

    @api.model
    def _cc_textile_composer_track_component(self, component, variant, ctx):
        """Collect a component row's on-hand / cost into the stock plan.

        The same variant appearing in several sets SUMS its on-hand values:
        each row is that set's contribution to the physical stock (e.g. the
        same dupatta bought 10 + 20 + 30 across three sets = 60 pieces).

        In edit mode (``only_touched_stock``) a variant's stock is re-set only
        when one of its rows was changed, and then to the sum of ALL its rows:
        the untouched rows still hold their share of the current stock.
        """
        on_hand = component.get('on_hand_qty')
        if on_hand in (None, '', False):
            on_hand = None
        else:
            on_hand = float(on_hand)
            all_rows = ctx.setdefault('all_qty_by_variant', {})
            all_rows[variant.id] = all_rows.get(variant.id, 0.0) + on_hand
            if not ctx['only_touched_stock'] or component.get('on_hand_touched'):
                ctx.setdefault('touched_variant_ids', set()).add(variant.id)
            if variant.id in ctx.get('touched_variant_ids', ()):
                ctx['qty_by_variant'][variant.id] = all_rows[variant.id]
        cost = component.get('cost_price')
        if cost not in (None, '', False) and float(cost) > 0:
            ctx['cost_by_variant'][variant.id] = float(cost)

    @api.model
    def _cc_textile_composer_resolve_component_variant(self, component, ctx, set_name):
        """Resolve/create the garment template and exact variant of one row."""
        template = self._cc_textile_get_or_create_garment(
            tmpl_id=component.get('garment_tmpl_id'),
            name=component.get('garment_name'),
            role=component.get('role_name'),
            price=component.get('price') or 0.0,
            cache=ctx['garment_cache'],
            public_categ_cache=ctx['public_categ_cache'],
        )
        if not template:
            raise UserError(_(
                'Select or name a garment for every component of set "%s".', set_name
            ))
        colour_value = self._cc_textile_resolve_value(
            ctx['colour_attr'], component.get('colour_value_id'),
            component.get('colour_name'), create=True,
        )
        size_value = self._cc_textile_resolve_value(
            ctx['size_attr'], component.get('size_value_id'),
            component.get('size_name'), create=True,
        )
        return self._cc_textile_resolve_or_create_variant(template, colour_value, size_value)

    @api.model
    def _cc_textile_composer_build_new_set(self, set_data, ctx):
        """Create one new set kit from its payload row.

        Returns ``(set_bundle, component_results)``. Shared by the create flow
        and the edit flow (a set added while editing builds identically).
        """
        set_name = (set_data.get('set_name') or '').strip()
        if not set_name:
            raise UserError(_('Enter a name for every new set.'))
        components = set_data.get('components') or []
        if not components:
            raise UserError(_('Add at least one garment to set "%s".', set_name))

        component_lines = []
        component_results = []
        comp_sequence = 10
        for component in components:
            variant = self._cc_textile_composer_resolve_component_variant(
                component, ctx, set_name
            )
            component_lines.append({
                'product_id': variant.id,
                'quantity': component.get('quantity') or 1.0,
                'sequence': comp_sequence,
            })
            component_results.append({'payload': component, 'variant': variant})
            comp_sequence += 10
            self._cc_textile_composer_track_component(component, variant, ctx)

        set_template = self._cc_textile_composer_track_template(
            set_data.get('template_id'), ctx
        )
        same_set = self._cc_textile_composer_find_identical_set(component_lines, set_data)
        if same_set:
            # The exact same garments at the same prices already form a set:
            # share it instead of creating "Set 9079 XXL PINK" twice.
            return same_set, component_results
        set_bundle = self.env['cc.textile.bundle']._cc_textile_create_kit(
            name=set_name,
            price=set_data.get('set_price') or 0.0,
            lines=component_lines,
            kind='set',
            categ=ctx['set_category'],
            public_categs=self._cc_textile_kit_public_categs(
                set_template, ctx['set_public_root'], cache=ctx['public_categ_cache'],
            ),
            publish=False,
            company=ctx['company'],
            assign_barcode=False,
        )
        if set_template:
            set_bundle.cc_textile_template_id = set_template.id
        return set_bundle, component_results

    @api.model
    def _cc_textile_composer_find_identical_set(self, component_lines, set_data):
        """An active set kit with exactly these garments and quantities, the
        same set price and the same customer-type prices -- or nothing."""
        wanted = sorted((line['product_id'], float(line['quantity'])) for line in component_lines)
        candidates = self.env['cc.textile.bundle.line'].search([
            ('product_id', '=', wanted[0][0]),
            ('bundle_id.kind', '=', 'set'),
            ('bundle_id.active', '=', True),
            ('bundle_id.product_id', '!=', False),
        ]).bundle_id
        price = float(set_data.get('set_price') or 0.0)
        ct_prices = {
            int(ct_id): round(float(value), 2)
            for ct_id, value in (set_data.get('set_ct_prices') or {}).items()
            if value not in (None, '', False)
        }
        for kit in candidates:
            have = sorted((line.product_id.id, float(line.quantity)) for line in kit.line_ids)
            if have != wanted or round(kit.product_tmpl_id.list_price, 2) != round(price, 2):
                continue
            existing_ct = self._cc_textile_composer_set_ct_prices(kit)
            if any(round(float(existing_ct.get(ct_id, -1)), 2) != value
                   for ct_id, value in ct_prices.items()):
                continue
            return kit
        return self.env['cc.textile.bundle']

    @api.model
    def _cc_textile_composer_track_template(self, template_id, ctx):
        """Resolve a set row's bundle template and remember it for the bundle."""
        template = self.env['cc.textile.bundle.template'].browse(
            template_id or 0
        ).exists()
        if template:
            ctx['templates_used'] |= template
        return template

    @api.model
    def _cc_textile_composer_build(self, payload):
        """Build the kit chain and return a structured map of what was created.

        Returns ``{'bundle': <bundle>, 'sets': [{'payload', 'set_bundle',
        'components': [{'payload', 'variant'}]}], 'stock_plan':
        {'qty_by_variant', 'cost_by_variant', 'location'}}``. ``components`` is
        empty for existing-set rows. The map lets the pricing hook correlate
        each payload level (piece / set / bundle) with the created product it
        must price; the stock plan is applied by the caller (plain adjustment
        or purchase reception), NOT here.
        """
        bundle_name = (payload.get('bundle_name') or '').strip()
        if not bundle_name:
            raise UserError(_('Enter a bundle name.'))
        sets = payload.get('sets') or []
        if not sets:
            raise UserError(_('Add at least one set to the bundle.'))
        location = self._cc_textile_composer_resolve_location(payload.get('location_id'))
        splits = self._cc_textile_composer_resolve_splits(payload.get('location_splits'), location)

        Bundle = self.env['cc.textile.bundle']
        ctx = self._cc_textile_composer_new_build_ctx()
        bundle_category = self.env['product.category'].browse(payload.get('category_id')).exists()
        if not bundle_category:
            bundle_category = self.env.ref(
                'cc_textile_set_builder.cc_textile_bundle_product_category', raise_if_not_found=False
            )
        public_categs = self.env['product.public.category'].browse(
            payload.get('public_categ_ids') or []
        ).exists()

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
                # A reused set already carries its own template: the bundle must
                # still gain that template's website category.
                self._cc_textile_composer_track_template(
                    set_bundle.cc_textile_template_id.id, ctx
                )
                kit_product = set_bundle.product_id
            else:
                set_bundle, component_results = self._cc_textile_composer_build_new_set(
                    set_data, ctx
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

        bundle = Bundle._cc_textile_create_kit(
            name=bundle_name,
            price=payload.get('bundle_price') or 0.0,
            lines=set_kit_lines,
            kind='bundle',
            categ=bundle_category,
            public_categs=public_categs | self._cc_textile_composer_bundle_public_categs(ctx),
            publish=bool(payload.get('publish')),
            company=ctx['company'],
            assign_barcode=False,
        )
        if len(ctx['templates_used']) == 1:
            bundle.cc_textile_template_id = ctx['templates_used'].id

        design_no = (
            (payload.get('design_no') or '').strip()
            or cc_textile_extract_design_no(bundle_name)
        )
        if design_no:
            (bundle | new_sets).write({'design_no': design_no})

        products = bundle.product_id | new_sets.mapped('product_id')
        products._cc_textile_assign_missing_barcodes()

        return {
            'bundle': bundle,
            'sets': set_results,
            # On-hand summed per variant across all set rows; applied by the caller.
            'stock_plan': {
                'qty_by_variant': ctx['qty_by_variant'],
                'cost_by_variant': ctx['cost_by_variant'],
                'location': location,
                # [(location, bundles)] sent away from the main location.
                'splits': splits,
            },
        }

    @api.model
    def _cc_textile_composer_after_create(self, build_result, payload):
        """Post-creation hook. No-op in the base module.

        ``cc_textile_set_customer_type_pricing`` overrides this to write managed
        customer-type pricelist rules for the bundle, its new sets and their
        garment variants using the ``*_ct_prices`` entries in ``payload``.
        """
        return
