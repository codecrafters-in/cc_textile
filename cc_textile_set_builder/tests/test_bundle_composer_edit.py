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
