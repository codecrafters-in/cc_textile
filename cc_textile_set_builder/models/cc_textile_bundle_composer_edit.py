import re

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.fields import Command

from .cc_textile_bundle import cc_textile_extract_design_no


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
        colour_attr, size_attr = self._cc_textile_axis_attributes()

        entries = []
        variant_ids = set()
        for line in bundle.line_ids.sorted(lambda l: (l.sequence, l.id)):
            set_kit = line.product_id.product_tmpl_id.cc_textile_bundle_id
            if not set_kit or set_kit.kind != 'set':
                continue
            entries.append((line, set_kit))
            variant_ids.update(set_kit.line_ids.product_id.ids)
        stock_by_location = self._cc_textile_composer_bundle_stock_by_location(
            bundle, list(variant_ids)
        )
        # Edit the stock where the bundle actually lies (the main location
        # chosen at creation keeps the most pieces), not the last-used one.
        location_id = (
            stock_by_location[0]['location_id'] if stock_by_location
            else self._cc_textile_composer_default_location_id()
        )
        stock = self.composer_stock_at_location(list(variant_ids), location_id)

        # How many OTHER bundles use each set: one grouped query for all sets.
        shared_counts = dict(self.env['cc.textile.bundle.line']._read_group(
            [
                ('product_id', 'in', [line.product_id.id for line, _kit in entries]),
                ('bundle_id', '!=', bundle.id),
                ('bundle_id.kind', '=', 'bundle'),
            ],
            groupby=['product_id'],
            aggregates=['__count'],
        ))
        set_rows = []
        for line, set_kit in entries:
            shared_count = shared_counts.get(line.product_id, 0)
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
        self._cc_textile_composer_split_shared_on_hand(set_rows)

        publish = (
            bool(template.website_published)
            if 'website_published' in template._fields else False
        )
        return {
            'bundle_id': bundle.id,
            'bundle_name': bundle.name,
            'design_no': bundle.design_no or cc_textile_extract_design_no(bundle.name) or '',
            'bundle_price': template.list_price,
            'bundle_ct_prices': self._cc_textile_composer_template_ct_prices(template),
            'bundle_images': self._cc_textile_composer_product_images(template),
            'category_id': template.categ_id.id,
            'public_categ_ids': template.public_categ_ids.ids,
            'publish': publish,
            'location_id': location_id,
            'stock_by_location': stock_by_location,
            'sets': set_rows,
        }

    @api.model
    def _cc_textile_composer_bundle_stock_by_location(self, bundle, variant_ids=None):
        """Where this bundle's pieces are, main location (most pieces) first."""
        return bundle._cc_textile_stock_rows()[bundle.id]

    @api.model
    def _cc_textile_composer_split_shared_on_hand(self, set_rows):
        """Give every component row its share of the variant's stock.

        A variant used in several sets (e.g. a size-less dupatta) has ONE
        stock figure. The On-hand column holds each row's contribution and
        the save sums the rows, so the rows must add up to the real stock:
        30 dupattas over 3 sets show 10 each, not 30 each.
        Shares follow the per-set quantity; the first row takes the rounding
        remainder. ``on_hand_qty`` keeps the full stock (At Location column).
        """
        rows_by_variant = {}
        for set_row in set_rows:
            for component in set_row['components']:
                component['on_hand_share'] = component['on_hand_qty']
                rows_by_variant.setdefault(component['variant_id'], []).append(component)
        for rows in rows_by_variant.values():
            if len(rows) < 2:
                continue
            total = rows[0]['on_hand_qty'] or 0.0
            weights = [max(row['quantity'] or 0.0, 0.0) or 1.0 for row in rows]
            weight_sum = sum(weights)
            whole = float(total).is_integer()
            shares = []
            for weight in weights:
                share = total * weight / weight_sum
                shares.append(float(int(share)) if whole else round(share, 2))
            shares[0] = round(shares[0] + total - sum(shares), 2)
            for row, share in zip(rows, shares):
                row['on_hand_share'] = share

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------
    @api.model
    def composer_update(self, bundle_id, payload):
        """Apply the edited composer state to an existing bundle as a diff."""
        # Sizes are refreshed once at the end, not by every line written.
        self = self.with_context(cc_textile_skip_size_refresh=True)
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
        self._cc_textile_composer_check_required(payload)
        location = self._cc_textile_composer_resolve_location(payload.get('location_id'))
        ctx = self._cc_textile_composer_new_build_ctx(only_touched_stock=True)

        payload, design_no = self._cc_textile_composer_apply_design_change(bundle, payload)
        # The design change swaps the old number out of the set/garment names
        # in a new payload: read the sets from it, not the stale list above.
        sets = payload.get('sets') or []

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

        if design_no:
            (bundle | new_sets).filtered(lambda b: b.design_no != design_no).write(
                {'design_no': design_no}
            )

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
        (bundle | bundle.member_set_ids)._cc_textile_after_kit_change()
        self._cc_textile_composer_remember_location(location)

        return {
            'type': 'ir.actions.act_window',
            'name': bundle.product_tmpl_id.display_name,
            'res_model': 'product.template',
            'res_id': bundle.product_tmpl_id.id,
            'view_mode': 'form',
            'views': [[False, 'form']],
        }

    # ------------------------------------------------------------------
    # Design number: check + rename in place
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_swap_design_token(self, text, old, new):
        """Replace ``old`` as a whole token (case-insensitive) with ``new``."""
        if not text or not old:
            return text
        pattern = r'(?<![A-Za-z0-9])%s(?![A-Za-z0-9])' % re.escape(old)
        return re.sub(pattern, lambda m: new, text, flags=re.IGNORECASE)

    @api.model
    def _cc_textile_composer_design_family(self, bundle):
        """Records tied to a bundle's garments.

        Returns ``(sets, garments, all_sets, other_bundles)``: the bundle's own
        set kits, their garment templates, every set kit using any of those
        garments, and every OTHER bundle built from those set kits.
        """
        Bundle = self.env['cc.textile.bundle']
        sets = Bundle
        for line in bundle.line_ids:
            kit = line.product_id.product_tmpl_id.cc_textile_bundle_id
            if kit and kit.kind == 'set':
                sets |= kit
        garments = sets.line_ids.product_id.product_tmpl_id
        all_sets = sets
        other_bundles = Bundle
        if garments:
            all_sets |= Bundle.search([
                ('kind', '=', 'set'),
                ('line_ids.product_id.product_tmpl_id', 'in', garments.ids),
            ])
            other_bundles = Bundle.search([
                ('kind', '=', 'bundle'),
                ('id', '!=', bundle.id),
                ('line_ids.product_id.product_tmpl_id.cc_textile_bundle_id', 'in', all_sets.ids),
            ])
        return sets, garments, all_sets, other_bundles

    @api.model
    def composer_check_duplicate(self, sets, bundle_id=False):
        """Active bundles made of exactly these sets (same garments, same
        quantities) -- the bundle the user is about to build already exists.

        ``sets``: ``[{'quantity', 'set_id'}]`` for a picked existing set, or
        ``[{'quantity', 'components': [[variant_id, qty], ...]}]``. Rows with
        a garment that does not exist yet cannot be duplicates.
        """
        Kit = self.env['cc.textile.bundle']
        Line = self.env['cc.textile.bundle.line']

        def signature(pairs):
            return tuple(sorted((int(variant_id), float(qty)) for variant_id, qty in pairs))

        existing = Kit.browse([row['set_id'] for row in sets or [] if row.get('set_id')]).exists()
        target = []
        for row in sets or []:
            if row.get('set_id'):
                kit = existing.filtered(lambda k: k.id == row['set_id'])
                pairs = [(line.product_id.id, line.quantity) for line in kit.line_ids]
            else:
                pairs = row.get('components') or []
            if not pairs or not all(variant_id for variant_id, _qty in pairs):
                return []
            target.append((signature(pairs), float(row.get('quantity') or 1.0)))
        if not target:
            return []
        target.sort()

        variant_ids = list({vid for sig, _q in target for vid, _qty in sig})
        set_kits = Line.search([
            ('product_id', 'in', variant_ids),
            ('bundle_id.kind', '=', 'set'),
            ('bundle_id.active', '=', True),
        ]).bundle_id.filtered('product_id')
        if not set_kits:
            return []
        set_signature = {
            kit.product_id.id: signature((line.product_id.id, line.quantity) for line in kit.line_ids)
            for kit in set_kits
        }
        bundles = Line.search([
            ('product_id', 'in', list(set_signature)),
            ('bundle_id.kind', '=', 'bundle'),
            ('bundle_id.active', '=', True),
        ]).bundle_id - Kit.browse(bundle_id or [])
        found = []
        for bundle in bundles:
            parts = [
                (set_signature.get(line.product_id.id), float(line.quantity))
                for line in bundle.line_ids
            ]
            if all(sig for sig, _q in parts) and sorted(parts) == target:
                found.append({
                    'id': bundle.id, 'name': bundle.name, 'code': bundle.code or '',
                    'sizes': bundle.size_names or '', 'colours': bundle.colour_names or '',
                })
        return found

    @api.model
    def composer_check_design(self, design_no, bundle_id=False):
        design = (design_no or '').strip()
        result = {'design_no': design, 'bundles': [], 'garments': [], 'shared_bundles': []}
        Bundle = self.env['cc.textile.bundle']
        own = Bundle.browse(bundle_id).exists() if bundle_id else Bundle
        own_garments = self.env['product.template']
        if own:
            if own.kind == 'bundle':
                _sets, own_garments, _all_sets, others = self._cc_textile_composer_design_family(own)
                result['shared_bundles'] = [
                    {'id': b.id, 'name': b.name, 'code': b.code or ''} for b in others
                ]
        if not design:
            return result
        domain = [('kind', '=', 'bundle'), ('design_no', '=ilike', design)]
        if own:
            domain.append(('id', '!=', own.id))
        result['bundles'] = [
            {'id': b.id, 'name': b.name, 'code': b.code or ''}
            for b in Bundle.search(domain, limit=20)
        ]
        candidates = self.env['product.template'].search([
            ('name', '=ilike', '% ' + design),
            ('cc_textile_bundle_id', '=', False),
            ('cc_textile_set_id', '=', False),
            ('cc_textile_set_option_id', '=', False),
        ], limit=100) - own_garments
        garments = candidates.filtered(
            lambda t: (t.name or '').split()[-1:] and t.name.split()[-1].lower() == design.lower()
        )[:20]
        result['garments'] = [{'id': t.id, 'name': t.name} for t in garments]
        return result

    @api.model
    def _cc_textile_composer_apply_design_change(self, bundle, payload):
        """Rename the design everywhere when the payload changes it.

        Returns ``(payload, effective_design_no)``; the returned payload has the
        old token swapped for the new one so the diff does not write old names
        back.
        """
        old = bundle.design_no or cc_textile_extract_design_no(bundle.name)
        new = (payload.get('design_no') or '').strip()
        if not new:
            return payload, old
        if not old or old.lower() == new.lower():
            return payload, new
        found = self.composer_check_design(new, bundle.id)
        if found['bundles'] or found['garments']:
            where = ', '.join(
                [b['name'] for b in found['bundles']] + [g['name'] for g in found['garments']]
            )
            raise UserError(_(
                'Design %(new)s already exists (%(where)s). '
                'Pick another number or open that design.',
                new=new, where=where,
            ))
        swap = self._cc_textile_swap_design_token
        _sets, garments, all_sets, other_bundles = self._cc_textile_composer_design_family(bundle)
        for record in garments:
            name = swap(record.name, old, new)
            if name != record.name:
                self._cc_textile_set_name_all_langs(record, name)
        for kit in all_sets | bundle | other_bundles:
            name = swap(kit.name, old, new)
            if name != kit.name:
                kit.name = name
            template = kit.product_tmpl_id
            if template:
                tname = swap(template.name, old, new)
                if tname != template.name:
                    self._cc_textile_set_name_all_langs(template, tname)
        same_design = (all_sets | other_bundles).filtered(
            lambda r: (
                (r.design_no or cc_textile_extract_design_no(r.name) or '').lower()
                == old.lower()
            )
        )
        (bundle | same_design).write({'design_no': new})

        payload = dict(payload)
        payload['bundle_name'] = swap(payload.get('bundle_name'), old, new)
        new_sets = []
        for set_data in payload.get('sets') or []:
            set_data = dict(set_data)
            set_data['set_name'] = swap(set_data.get('set_name'), old, new)
            set_data['components'] = [
                dict(c, garment_name=swap(c.get('garment_name'), old, new))
                for c in (set_data.get('components') or [])
            ]
            new_sets.append(set_data)
        payload['sets'] = new_sets
        return payload, new

    @api.model
    def _cc_textile_set_name_all_langs(self, records, name):
        """Write a product name in EVERY installed language.

        ``name`` is translated: a plain write only changes the user's language
        (e.g. en_IN) while the website reads its own (en_US) and keeps showing
        the old name. Renames from the builder must land everywhere.
        """
        # The user's language and the website's (en_US) are the two that can
        # disagree; checking just those avoids one read per language.
        stale = records.filtered(
            lambda record: record.name != name
            or record.with_context(lang='en_US').name != name
        )
        if not stale:
            return
        translations = dict.fromkeys(
            [code for code, _label in self.env['res.lang'].get_installed()], name
        )
        for record in stale:
            record.update_field_translations('name', translations)

    @api.model
    def _cc_textile_composer_update_bundle_header(self, bundle, payload):
        template = bundle.product_tmpl_id
        name = payload['bundle_name'].strip()
        if bundle.name != name:
            bundle.name = name
        self._cc_textile_set_name_all_langs(template, name)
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
        if set_template:
            self._cc_textile_set_name_all_langs(set_template, set_name)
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
