from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleComposerEdit(TransactionCase):
    """Edit mode: state reconstruction + diff-based update."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env['cc.textile.bundle.composer']
        cls.colour = cls.env['product.attribute'].create({
            'name': 'ED Colour',
            'display_type': 'color',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [
                Command.create({'name': 'ED Red'}),
                Command.create({'name': 'ED Blue'}),
            ],
        })
        cls.size = cls.env['product.attribute'].create({
            'name': 'Size',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'ED M'})],
        })
        cls.red = cls.colour.value_ids.filtered(lambda v: v.name == 'ED Red')
        cls.blue = cls.colour.value_ids.filtered(lambda v: v.name == 'ED Blue')
        cls.m = cls.size.value_ids[:1]
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1
        )
        cls.rack = cls.env['stock.location'].create({
            'name': 'ED Rack',
            'usage': 'internal',
            'location_id': cls.warehouse.lot_stock_id.id,
        })

    def _component(self, name, colour, on_hand, cost=100.0, price=200.0, qty=1):
        return {
            'role_name': 'Kurti',
            'garment_name': name,
            'colour_value_id': colour.id,
            'size_value_id': self.m.id,
            'price': price,
            'cost_price': cost,
            'quantity': qty,
            'on_hand_qty': on_hand,
        }

    def _create_bundle(self, name='ED Bundle'):
        action = self.composer.composer_create({
            'bundle_name': name,
            'bundle_price': 700,
            'location_id': self.rack.id,
            'sets': [{
                'mode': 'new', 'set_name': name + ' Set', 'set_price': 700, 'quantity': 1,
                'components': [
                    self._component(name + ' Kurti', self.red, 10),
                    self._component(name + ' Bottom', self.red, 10, cost=80.0, price=150.0),
                ],
            }],
        })
        return self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id

    def _edit_state(self, bundle):
        state = self.composer.composer_load({'bundle_id': bundle.id})['edit']
        self.assertTrue(state)
        return state

    def test_edit_state_round_trip(self):
        bundle = self._create_bundle('ED Load')
        state = self._edit_state(bundle)
        self.assertEqual(state['bundle_name'], 'ED Load')
        self.assertEqual(state['bundle_price'], 700)
        self.assertEqual(len(state['sets']), 1)
        set_row = state['sets'][0]
        self.assertEqual(set_row['mode'], 'edit')
        self.assertEqual(set_row['set_name'], 'ED Load Set')
        self.assertEqual(set_row['shared_count'], 0)
        self.assertEqual(len(set_row['components']), 2)
        kurti_row = [c for c in set_row['components'] if 'Kurti' in c['garment_name']][0]
        self.assertTrue(kurti_row['variant_id'])
        self.assertEqual(kurti_row['colour_name'], 'ED Red')
        self.assertEqual(kurti_row['cost_price'], 100.0)
        self.assertEqual(kurti_row['on_hand_qty'], 10,
                         'on-hand must be read at the remembered location')

    def test_update_rename_qty_add_remove(self):
        bundle = self._create_bundle('ED Diff')
        state = self._edit_state(bundle)
        set_row = state['sets'][0]
        set_kit = self.env['cc.textile.bundle'].browse(set_row['set_bundle_id'])
        kurti_row = [c for c in set_row['components'] if 'Kurti' in c['garment_name']][0]
        bottom_row = [c for c in set_row['components'] if 'Bottom' in c['garment_name']][0]

        payload = {
            'bundle_name': 'ED Diff Renamed',
            'bundle_price': 800,
            'location_id': self.rack.id,
            'sets': [{
                'mode': 'edit',
                'set_bundle_id': set_row['set_bundle_id'],
                'set_name': 'ED Diff Set Renamed',
                'set_price': 800,
                'quantity': 2,
                'components': [
                    # Kept, qty 1 -> 3, re-count stock 10 -> 4.
                    dict(kurti_row, quantity=3, on_hand_qty=4, on_hand_touched=True),
                    # Bottom is dropped (absent), Dupatta is added.
                    self._component('ED Diff Dupatta', self.red, 7, cost=60.0, price=90.0),
                ],
            }],
        }
        self.composer.composer_update(bundle.id, payload)

        self.assertEqual(bundle.name, 'ED Diff Renamed')
        self.assertEqual(bundle.product_tmpl_id.name, 'ED Diff Renamed')
        self.assertEqual(bundle.product_tmpl_id.list_price, 800)
        self.assertEqual(set_kit.name, 'ED Diff Set Renamed')

        # Bundle line + BoM follow the set qty change.
        bundle_line = bundle.line_ids.filtered(
            lambda l: l.product_id == set_kit.product_id
        )
        self.assertEqual(bundle_line.quantity, 2)
        bom_line = bundle.bom_id.bom_line_ids.filtered(
            lambda l: l.product_id == set_kit.product_id
        )
        self.assertEqual(bom_line.product_qty, 2)

        # Component diff: kurti kept (qty 3), bottom removed, dupatta added.
        products = set_kit.line_ids.product_id
        names = products.mapped('name')
        self.assertTrue(any('Kurti' in name for name in names))
        self.assertTrue(any('Dupatta' in name for name in names))
        self.assertFalse(any('Bottom' in name for name in names))
        self.assertEqual(len(set_kit.bom_id.bom_line_ids), 2,
                         'set BoM must follow component add/remove')
        kurti_variant = self.env['product.product'].browse(kurti_row['variant_id'])
        kurti_bom = set_kit.bom_id.bom_line_ids.filtered(
            lambda l: l.product_id == kurti_variant
        )
        self.assertEqual(kurti_bom.product_qty, 3)

        # Stock: touched row re-counted to 4; new row counted at 7; the removed
        # bottom keeps its old stock (untouched).
        stock = self.composer.composer_stock_at_location(
            [kurti_variant.id], self.rack.id
        )
        self.assertEqual(stock[kurti_variant.id]['qty'], 4)
        dupatta = self.env['product.template'].search([('name', '=', 'ED Diff Dupatta')])
        stock = self.composer.composer_stock_at_location(
            [dupatta.product_variant_id.id], self.rack.id
        )
        self.assertEqual(stock[dupatta.product_variant_id.id]['qty'], 7)
        bottom_variant = self.env['product.product'].browse(bottom_row['variant_id'])
        stock = self.composer.composer_stock_at_location(
            [bottom_variant.id], self.rack.id
        )
        self.assertEqual(stock[bottom_variant.id]['qty'], 10,
                         'untouched rows must not be re-counted')

    def test_update_untouched_stock_not_recounted(self):
        bundle = self._create_bundle('ED Keep')
        state = self._edit_state(bundle)
        set_row = state['sets'][0]
        variant = self.env['product.product'].browse(
            set_row['components'][0]['variant_id']
        )
        # Someone sells 3 pieces meanwhile (simulated with a direct adjustment).
        self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': variant.id,
            'location_id': self.rack.id,
            'inventory_quantity_auto_apply': 7,
        })
        payload = {
            'bundle_name': 'ED Keep',
            'bundle_price': 700,
            'location_id': self.rack.id,
            'sets': [{
                'mode': 'edit',
                'set_bundle_id': set_row['set_bundle_id'],
                'set_name': set_row['set_name'],
                'set_price': set_row['set_price'],
                'quantity': 1,
                'components': [dict(row) for row in set_row['components']],
            }],
        }
        self.composer.composer_update(bundle.id, payload)
        stock = self.composer.composer_stock_at_location([variant.id], self.rack.id)
        self.assertEqual(stock[variant.id]['qty'], 7,
                         'saving without touching on-hand must not reset stock')

    def test_update_remove_set_keeps_set_kit(self):
        bundle = self._create_bundle('ED Drop')
        state = self._edit_state(bundle)
        set_row = state['sets'][0]
        set_kit = self.env['cc.textile.bundle'].browse(set_row['set_bundle_id'])

        payload = {
            'bundle_name': 'ED Drop',
            'bundle_price': 300,
            'location_id': self.rack.id,
            'sets': [{
                'mode': 'new', 'set_name': 'ED Drop Fresh', 'set_price': 300, 'quantity': 1,
                'components': [
                    self._component('ED Drop Fresh Kurti', self.blue, '', cost=50.0),
                ],
            }],
        }
        self.composer.composer_update(bundle.id, payload)

        self.assertTrue(set_kit.exists(), 'removed set kit must survive')
        self.assertNotIn(set_kit.product_id, bundle.line_ids.product_id)
        self.assertNotIn(set_kit.product_id, bundle.bom_id.bom_line_ids.product_id)
        fresh = self.env['cc.textile.bundle'].search([('name', '=', 'ED Drop Fresh')])
        self.assertEqual(len(fresh), 1)
        self.assertIn(fresh.product_id, bundle.line_ids.product_id)
        self.assertIn(fresh.product_id, bundle.bom_id.bom_line_ids.product_id)

    def test_shared_count_flag(self):
        bundle = self._create_bundle('ED Share')
        set_kit = bundle.member_set_ids
        self.composer.composer_create({
            'bundle_name': 'ED Share Second',
            'bundle_price': 700,
            'sets': [{'mode': 'existing', 'existing_set_id': set_kit.id, 'quantity': 1}],
        })
        state = self._edit_state(bundle)
        self.assertEqual(state['sets'][0]['shared_count'], 1)

    def test_bundle_line_unlink_syncs_bom(self):
        bundle = self._create_bundle('ED Unlink')
        set_kit = bundle.member_set_ids
        line = set_kit.line_ids[:1]
        product = line.product_id
        self.assertIn(product, set_kit.bom_id.bom_line_ids.product_id)
        line.unlink()
        self.assertNotIn(product, set_kit.bom_id.bom_line_ids.product_id,
                         'unlinking a bundle line must drop its BoM line too')

    # ------------------------------------------------------------------
    # A garment shared by several sets (e.g. one dupatta for every size)
    # ------------------------------------------------------------------
    def _create_shared_dupatta_bundle(self, name):
        """3 sets, each with its own kurti plus the SAME dupatta, 10 each."""
        sets = []
        for index, colour in enumerate((self.red, self.blue, self.red)):
            dupatta = dict(self._component(name + ' Dupatta', self.red, 10), role_name='Dupatta')
            sets.append({
                'mode': 'new', 'set_name': '%s Set %s' % (name, index), 'set_price': 700,
                'quantity': 1,
                'components': [
                    self._component('%s Kurti %s' % (name, index), colour, 10),
                    dupatta,
                ],
            })
        action = self.composer.composer_create({
            'bundle_name': name, 'bundle_price': 2100,
            'location_id': self.rack.id, 'sets': sets,
        })
        return self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id

    def _edit_payload(self, state, touch=None):
        """Echo the edit state back; ``touch`` = {(set index, garment): on_hand}."""
        touch = touch or {}
        sets = []
        for index, set_row in enumerate(state['sets']):
            components = []
            for row in set_row['components']:
                row = dict(row, on_hand_qty=row['on_hand_share'])
                key = (index, 'Dupatta' if 'Dupatta' in row['garment_name'] else 'Kurti')
                if key in touch:
                    row.update(on_hand_qty=touch[key], on_hand_touched=True)
                components.append(row)
            sets.append({
                'mode': 'edit', 'set_bundle_id': set_row['set_bundle_id'],
                'set_name': set_row['set_name'], 'set_price': set_row['set_price'],
                'quantity': 1, 'components': components,
            })
        return {
            'bundle_name': state['bundle_name'], 'bundle_price': state['bundle_price'],
            'location_id': self.rack.id, 'sets': sets,
        }

    def _dupatta_rows(self, state):
        return [
            row for set_row in state['sets'] for row in set_row['components']
            if 'Dupatta' in row['garment_name']
        ]

    def test_shared_dupatta_split_across_sets(self):
        bundle = self._create_shared_dupatta_bundle('EDS Split')
        rows = self._dupatta_rows(self._edit_state(bundle))
        self.assertEqual(len({row['variant_id'] for row in rows}), 1)
        self.assertEqual([row['on_hand_qty'] for row in rows], [30, 30, 30],
                         'At Location shows the real stock')
        self.assertEqual([row['on_hand_share'] for row in rows], [10, 10, 10],
                         'On-hand rows must add up to the 30 dupattas in stock')

    def test_shared_dupatta_uneven_split(self):
        bundle = self._create_shared_dupatta_bundle('EDS Odd')
        variant = self.env['product.product'].browse(
            self._dupatta_rows(self._edit_state(bundle))[0]['variant_id']
        )
        self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': variant.id, 'location_id': self.rack.id,
            'inventory_quantity_auto_apply': 31,
        })
        shares = [row['on_hand_share'] for row in self._dupatta_rows(self._edit_state(bundle))]
        self.assertEqual(shares, [11, 10, 10])

    def test_shared_dupatta_update_untouched_keeps_total(self):
        bundle = self._create_shared_dupatta_bundle('EDS Keep')
        state = self._edit_state(bundle)
        variant_id = self._dupatta_rows(state)[0]['variant_id']
        self.composer.composer_update(bundle.id, self._edit_payload(state))
        stock = self.composer.composer_stock_at_location([variant_id], self.rack.id)
        self.assertEqual(stock[variant_id]['qty'], 30)

    def test_shared_dupatta_update_one_row_sums_all_rows(self):
        bundle = self._create_shared_dupatta_bundle('EDS Touch')
        state = self._edit_state(bundle)
        variant_id = self._dupatta_rows(state)[0]['variant_id']
        # 5 more dupattas arrived for the first set: 15 + 10 + 10 = 35, never 90+.
        self.composer.composer_update(
            bundle.id, self._edit_payload(state, touch={(0, 'Dupatta'): 15})
        )
        stock = self.composer.composer_stock_at_location([variant_id], self.rack.id)
        self.assertEqual(stock[variant_id]['qty'], 35)
        # Re-opening shows the new total split again.
        shares = [row['on_hand_share'] for row in self._dupatta_rows(self._edit_state(bundle))]
        self.assertEqual(sum(shares), 35)

    # ------------------------------------------------------------------
    # Names in every language, required prices/sizes, list fields
    # ------------------------------------------------------------------
    def test_rename_reaches_every_language(self):
        """An en_IN user renames; the en_US website must see the new name."""
        self.env['res.lang']._activate_lang('en_IN')
        bundle = self._create_bundle('ED Lang')
        state = self._edit_state(bundle)
        payload = self._edit_payload(state)
        payload['bundle_name'] = 'ED Lang Renamed'
        payload['sets'][0]['set_name'] = 'ED Lang Renamed Set'
        self.composer.with_context(lang='en_IN').composer_update(bundle.id, payload)
        for lang in ('en_US', 'en_IN'):
            self.assertEqual(bundle.product_tmpl_id.with_context(lang=lang).name, 'ED Lang Renamed')
            self.assertEqual(
                bundle.member_set_ids.product_tmpl_id.with_context(lang=lang).name,
                'ED Lang Renamed Set',
            )

    def _new_payload(self, name, **overrides):
        payload = {
            'bundle_name': name, 'bundle_price': 700, 'location_id': self.rack.id,
            'sets': [{
                'mode': 'new', 'set_name': name + ' Set', 'set_price': 700, 'quantity': 1,
                'components': [self._component(name + ' Kurti', self.red, 1)],
            }],
        }
        payload.update(overrides)
        return payload

    def test_missing_prices_block_create(self):
        payload = self._new_payload('ED NoPrice', bundle_price=0)
        payload['sets'][0]['components'][0]['price'] = 0
        with self.assertRaisesRegex(UserError, 'Bundle price, ED NoPrice Kurti'):
            self.composer.composer_create(payload)

    def test_missing_size_blocks_create_except_dupatta(self):
        payload = self._new_payload('ED NoSize')
        payload['sets'][0]['components'][0]['size_value_id'] = False
        with self.assertRaisesRegex(UserError, 'Add a size for: ED NoSize Kurti'):
            self.composer.composer_create(payload)
        dupatta = dict(
            self._component('ED NoSize Dupatta', self.red, 1),
            role_name='Dupatta', size_value_id=False,
        )
        payload = self._new_payload('ED NoSize2')
        payload['sets'][0]['components'].append(dupatta)
        self.composer.composer_create(payload)

    def test_list_fields_sizes_and_stock(self):
        bundle = self._create_bundle('ED List')
        self.assertEqual(bundle.size_names, 'ED M')
        self.assertEqual(bundle.member_set_ids.size_names, 'ED M')
        self.assertEqual(bundle.stock_kits_total, 10)
        self.assertEqual(bundle.stock_by_location, '%s 10' % self.rack.complete_name)
