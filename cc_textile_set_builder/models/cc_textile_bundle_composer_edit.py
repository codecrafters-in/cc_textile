from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.fields import Command


class CcTextileBundleComposerEdit(models.TransientModel):
    """Edit mode of the bundle composer.

    Reopens an already-created bundle in the builder (state reconstructed from
    the real records) and applies the user's changes as a diff: rename, price
    changes, added/removed sets and garments, stock re-counts. Bundle lines
    whose product is not a set kit are ignored and survive updates untouched.
    """

    _inherit = 'cc.textile.bundle.composer'

    # ------------------------------------------------------------------
    # Pricing reader hooks (filled by cc_textile_set_customer_type_pricing)
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_composer_template_ct_prices(self, template):
        """Effective per-customer-type prices of a product template."""
        return {}

    @api.model
    def _cc_textile_composer_variant_ct_prices(self, variant):
        """Effective per-customer-type prices of a product variant."""
        return {}

    # ------------------------------------------------------------------
    # State reconstruction
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_composer_edit_state_payload(self, bundle_id):
        bundle = self.env['cc.textile.bundle'].browse(bundle_id).exists()
        if not bundle or bundle.kind != 'bundle' or not bundle.product_tmpl_id:
            return False
        template = bundle.product_tmpl_id
        location_id = self._cc_textile_composer_default_location_id()
        colour_attr, size_attr = self._cc_textile_axis_attributes()

        entries = []
        variant_ids = set()
        for line in bundle.line_ids.sorted(lambda l: (l.sequence, l.id)):
            set_kit = line.product_id.product_tmpl_id.cc_textile_bundle_id
            if not set_kit or set_kit.kind != 'set':
                continue
            entries.append((line, set_kit))
            variant_ids.update(set_kit.line_ids.product_id.ids)
        stock = self.composer_stock_at_location(list(variant_ids), location_id)

        BundleLine = self.env['cc.textile.bundle.line']
        set_rows = []
        for line, set_kit in entries:
            shared_count = BundleLine.search_count([
                ('product_id', '=', line.product_id.id),
                ('bundle_id', '!=', bundle.id),
                ('bundle_id.kind', '=', 'bundle'),
            ])
            components = []
            for set_line in set_kit.line_ids.sorted(lambda l: (l.sequence, l.id)):
                variant = set_line.product_id
                ptavs = variant.product_template_attribute_value_ids
                colour_ptav = ptavs.filtered(lambda v: v.attribute_id == colour_attr)[:1]
                size_ptav = ptavs.filtered(lambda v: v.attribute_id == size_attr)[:1]
                at_location = stock.get(variant.id) or {'qty': 0.0, 'available': 0.0}
                components.append({
                    'variant_id': variant.id,
                    'garment_tmpl_id': variant.product_tmpl_id.id,
                    'garment_name': variant.product_tmpl_id.name,
                    'role_name': variant.product_tmpl_id.categ_id.name or '',
                    'colour_value_id': (
                        colour_ptav.product_attribute_value_id.id if colour_ptav else False
                    ),
                    'colour_name': colour_ptav.name if colour_ptav else '',
                    'size_value_id': (
                        size_ptav.product_attribute_value_id.id if size_ptav else False
                    ),
                    'size_name': size_ptav.name if size_ptav else '',
                    'price': variant.product_tmpl_id.list_price,
                    'cost_price': variant.standard_price,
                    'quantity': set_line.quantity,
                    'on_hand_qty': at_location['qty'],
                    'available_at_location': at_location['available'],
                    'ct_prices': self._cc_textile_composer_variant_ct_prices(variant),
                    'images': self._cc_textile_composer_product_images(variant),
                    'label': variant.display_name,
                })
            set_template = set_kit.product_tmpl_id
            set_rows.append({
                'mode': 'edit',
                'set_bundle_id': set_kit.id,
                'template_id': set_kit.cc_textile_template_id.id,
                'set_name': set_kit.name,
                'set_price': set_template.list_price if set_template else set_kit.list_price,
                'quantity': line.quantity,
                'shared_count': shared_count,
                'set_ct_prices': self._cc_textile_composer_set_ct_prices(set_kit),
                'set_images': self._cc_textile_composer_product_images(set_template),
                'components': components,
            })

        publish = (
            bool(template.website_published)
            if 'website_published' in template._fields else False
        )
        return {
            'bundle_id': bundle.id,
            'bundle_name': bundle.name,
            'bundle_price': template.list_price,
            'bundle_ct_prices': self._cc_textile_composer_template_ct_prices(template),
            'bundle_images': self._cc_textile_composer_product_images(template),
            'category_id': template.categ_id.id,
            'public_categ_ids': template.public_categ_ids.ids,
            'publish': publish,
            'location_id': location_id,
            'sets': set_rows,
        }

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------
    @api.model
    def composer_update(self, bundle_id, payload):
        """Apply the edited composer state to an existing bundle as a diff."""
        payload = payload or {}
        bundle = self.env['cc.textile.bundle'].browse(bundle_id).exists()
        if not bundle or bundle.kind != 'bundle' or not bundle.product_tmpl_id:
            raise UserError(_('This bundle can no longer be edited in the builder.'))
        bundle_name = (payload.get('bundle_name') or '').strip()
        if not bundle_name:
            raise UserError(_('Enter a bundle name.'))
        sets = payload.get('sets') or []
        if not sets:
            raise UserError(_('Keep at least one set in the bundle.'))
        location = self._cc_textile_composer_resolve_location(payload.get('location_id'))
        ctx = self._cc_textile_composer_new_build_ctx(only_touched_stock=True)

        self._cc_textile_composer_update_bundle_header(bundle, payload)

        Bundle = self.env['cc.textile.bundle']
        lines_by_set = {}
        for line in bundle.line_ids:
            set_kit = line.product_id.product_tmpl_id.cc_textile_bundle_id
            if set_kit and set_kit.kind == 'set':
                lines_by_set[set_kit.id] = line

        new_sets = Bundle
        set_results = []
        kept_set_ids = set()
        sequence = 10
        for set_data in sets:
            mode = set_data.get('mode') or 'new'
            component_results = []
            if mode == 'edit':
                set_bundle = Bundle.browse(set_data.get('set_bundle_id') or 0).exists()
                line = lines_by_set.get(set_bundle.id) if set_bundle else None
                if not set_bundle or line is None:
                    raise UserError(_(
                        'A set being edited no longer belongs to this bundle. '
                        'Reload the builder and try again.'
                    ))
                kept_set_ids.add(set_bundle.id)
                component_results = self._cc_textile_composer_update_set(
                    set_bundle, set_data, ctx
                )
                self._cc_textile_composer_write_line(
                    line, set_data.get('quantity') or 1.0, sequence
                )
            elif mode == 'existing':
                set_bundle = Bundle.browse(set_data.get('existing_set_id') or 0).exists()
                if not set_bundle or set_bundle.kind != 'set' or not set_bundle.product_id:
                    raise UserError(_('Select a valid existing set for every "existing" row.'))
                self._cc_textile_composer_track_template(
                    set_bundle.cc_textile_template_id.id, ctx
                )
                quantity = set_data.get('quantity') or 1.0
                if set_bundle.id in lines_by_set:
                    kept_set_ids.add(set_bundle.id)
                    self._cc_textile_composer_write_line(
                        lines_by_set[set_bundle.id], quantity, sequence
                    )
                else:
                    kept_set_ids.add(set_bundle.id)
                    self._cc_textile_composer_append_bundle_line(
                        bundle, set_bundle.product_id, quantity, sequence
                    )
            else:
                # A set added while editing is new in its entirety: its rows'
                # on-hand values always count, touched flag or not.
                set_data = dict(set_data, components=[
                    dict(component, on_hand_touched=True)
                    for component in (set_data.get('components') or [])
                ])
                set_bundle, component_results = self._cc_textile_composer_build_new_set(
                    set_data, ctx
                )
                new_sets |= set_bundle
                self._cc_textile_composer_append_bundle_line(
                    bundle, set_bundle.product_id, set_data.get('quantity') or 1.0, sequence
                )
            set_results.append({
                'payload': set_data,
                'set_bundle': set_bundle,
                'components': component_results,
            })
            sequence += 10

        for set_id, line in lines_by_set.items():
            if set_id not in kept_set_ids:
                # Drop the bundle membership only -- the set kit itself may be
                # shared with other bundles or referenced by stock moves.
                line.unlink()

        # Only now is every set row resolved, so the bundle's website categories
        # can reflect the templates actually in play after the edit.
        self._cc_textile_composer_apply_public_categs(
            bundle.product_tmpl_id,
            self._cc_textile_composer_bundle_public_categs(ctx),
            ctx,
        )
        if len(ctx['templates_used']) == 1:
            bundle.cc_textile_template_id = ctx['templates_used'].id

        if new_sets:
            new_sets.product_id._cc_textile_assign_missing_barcodes()

        update_result = {
            'bundle': bundle,
            'sets': set_results,
            'stock_plan': {
                'qty_by_variant': ctx['qty_by_variant'],
                'cost_by_variant': ctx['cost_by_variant'],
                'location': location,
            },
        }
        self._cc_textile_composer_apply_costs(update_result)
        self._cc_textile_composer_apply_inventory_update(update_result, payload)
        self._cc_textile_composer_after_update(update_result, payload)
        self._cc_textile_composer_remember_location(location)

        return {
            'type': 'ir.actions.act_window',
            'name': bundle.product_tmpl_id.display_name,
            'res_model': 'product.template',
            'res_id': bundle.product_tmpl_id.id,
            'view_mode': 'form',
            'views': [[False, 'form']],
        }

    @api.model
    def _cc_textile_composer_update_bundle_header(self, bundle, payload):
        template = bundle.product_tmpl_id
        name = payload['bundle_name'].strip()
        if bundle.name != name:
            bundle.name = name
        if template.name != name:
            template.name = name
        price = payload.get('bundle_price') or 0.0
        if template.list_price != price:
            template.list_price = price
        category = self.env['product.category'].browse(
            payload.get('category_id') or 0
        ).exists()
        if category and template.categ_id != category:
            template.categ_id = category
        if payload.get('public_categ_ids') is not None:
            publics = self.env['product.public.category'].browse(
                payload.get('public_categ_ids') or []
            ).exists()
            # Union, not replace: the derived Bundles/<template> categories are
            # applied after the set loop and must not be dropped here.
            target = template.public_categ_ids | publics
            if set(template.public_categ_ids.ids) != set(target.ids):
                template.public_categ_ids = [Command.set(target.ids)]
        if 'website_published' in template._fields:
            publish = bool(payload.get('publish'))
            if template.website_published != publish:
                template.website_published = publish

    @api.model
    def _cc_textile_composer_update_set(self, set_bundle, set_data, ctx):
        """Diff one kept set: rename/reprice, add/update/remove components."""
        set_name = (set_data.get('set_name') or '').strip()
        if not set_name:
            raise UserError(_('Enter a name for every set.'))
        if set_bundle.name != set_name:
            set_bundle.name = set_name
        set_template = set_bundle.product_tmpl_id
        if set_template and set_template.name != set_name:
            set_template.name = set_name
        set_price = set_data.get('set_price') or 0.0
        if set_template and set_template.list_price != set_price:
            set_template.list_price = set_price

        bundle_template = self._cc_textile_composer_track_template(
            set_data.get('template_id') or set_bundle.cc_textile_template_id.id, ctx
        )
        if bundle_template and set_bundle.cc_textile_template_id != bundle_template:
            set_bundle.cc_textile_template_id = bundle_template.id
        self._cc_textile_composer_apply_public_categs(
            set_template,
            self._cc_textile_kit_public_categs(
                bundle_template, ctx['set_public_root'], cache=ctx['public_categ_cache'],
            ),
            ctx,
        )

        components = set_data.get('components') or []
        if not components:
            raise UserError(_('Keep at least one garment in set "%s".', set_name))

        current_by_variant = {line.product_id.id: line for line in set_bundle.line_ids}
        seen_variant_ids = set()
        component_results = []
        comp_sequence = 10
        for component in components:
            variant_id = component.get('variant_id')
            if variant_id and variant_id in current_by_variant:
                variant = current_by_variant[variant_id].product_id
            else:
                # New/changed row: resolve like the create flow. It may still
                # land on a variant already in the set (re-picked manually).
                variant = self._cc_textile_composer_resolve_component_variant(
                    component, ctx, set_name
                )
            quantity = component.get('quantity') or 1.0
            is_new_line = variant.id not in current_by_variant
            if is_new_line:
                line = self.env['cc.textile.bundle.line'].create({
                    'bundle_id': set_bundle.id,
                    'product_id': variant.id,
                    'quantity': quantity,
                    'sequence': comp_sequence,
                })
                line._sync_bom_line_quantity()
            else:
                self._cc_textile_composer_write_line(
                    current_by_variant[variant.id], quantity, comp_sequence
                )
            seen_variant_ids.add(variant.id)

            price = component.get('price')
            if price not in (None, '', False):
                garment_template = variant.product_tmpl_id
                if garment_template.list_price != float(price):
                    garment_template.list_price = float(price)
            # A row added during the edit is new: its on-hand always counts.
            self._cc_textile_composer_track_component(
                dict(component, on_hand_touched=True) if is_new_line else component,
                variant, ctx,
            )
            component_results.append({'payload': component, 'variant': variant})
            comp_sequence += 10

        for variant_id, line in current_by_variant.items():
            if variant_id not in seen_variant_ids:
                line.unlink()
        return component_results

    @api.model
    def _cc_textile_composer_write_line(self, line, quantity, sequence):
        updates = {}
        if line.quantity != quantity:
            updates['quantity'] = quantity
        if line.sequence != sequence:
            updates['sequence'] = sequence
        if updates:
            line.write(updates)

    @api.model
    def _cc_textile_composer_append_bundle_line(self, bundle, product, quantity, sequence):
        line = self.env['cc.textile.bundle.line'].create({
            'bundle_id': bundle.id,
            'product_id': product.id,
            'quantity': quantity,
            'sequence': sequence,
        })
        line._sync_bom_line_quantity()
        return line

    @api.model
    def _cc_textile_composer_apply_inventory_update(self, update_result, payload):
        """Stock for edited rows only. With purchasing on at piece granularity,
        only the POSITIVE part of each re-count arrives via a purchase order;
        decreases fall back to a plain adjustment. At bundle/set granularity
        the PO alone drives the incoming stock (receipt explodes the kits)."""
        plan = update_result['stock_plan']
        purchase = payload.get('purchase') or {}
        if purchase.get('enabled') and (purchase.get('granularity') or 'piece') != 'piece':
            update_result['purchase_order'] = self._cc_textile_composer_apply_purchase(
                update_result, plan, purchase
            )
            return
        qty_by_variant = plan['qty_by_variant']
        if not qty_by_variant:
            return
        if not purchase.get('enabled'):
            self._cc_textile_apply_stock(qty_by_variant, plan['location'])
            return
        current = self.composer_stock_at_location(
            list(qty_by_variant), plan['location'].id
        )
        purchase_qty = {}
        adjust_qty = {}
        for variant_id, qty in qty_by_variant.items():
            delta = qty - current[variant_id]['qty']
            if delta > 1e-6:
                purchase_qty[variant_id] = delta
            elif delta < -1e-6:
                adjust_qty[variant_id] = qty
        if purchase_qty:
            purchase_plan = dict(plan, qty_by_variant=purchase_qty)
            update_result['purchase_order'] = self._cc_textile_composer_apply_purchase(
                update_result, purchase_plan, purchase
            )
        if adjust_qty:
            self._cc_textile_apply_stock(adjust_qty, plan['location'])

    @api.model
    def _cc_textile_composer_after_update(self, update_result, payload):
        """Post-update hook. No-op in the base module.

        ``cc_textile_set_customer_type_pricing`` overrides this to re-apply the
        managed customer-type pricelist rules for the edited chain.
        """
        return
