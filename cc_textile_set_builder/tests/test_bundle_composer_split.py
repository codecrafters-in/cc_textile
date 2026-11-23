from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleComposerSplit(TransactionCase):
    """Stock of a new bundle split over several locations at build time."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env['cc.textile.bundle.composer']
        cls.vendor = cls.env['res.partner'].create({
            'name': 'Split Vendor', 'is_company': True, 'supplier_rank': 1,
        })
        cls.colour = cls.env['product.attribute'].create({
            'name': 'Split Colour',
            'display_type': 'color',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'Split Red'})],
        })
        cls.size = cls.env['product.attribute'].create({
            'name': 'Size',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'Split M'})],
        })
        cls.red = cls.colour.value_ids[:1]
        cls.m = cls.size.value_ids[:1]
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1
        )
        cls.stock = cls.warehouse.lot_stock_id
        # A godown next to WH/Stock, not inside it.
        cls.godown = cls.env['stock.location'].create({
            'name': 'Split Godown',
            'usage': 'internal',
            'location_id': cls.warehouse.view_location_id.id,
        })
        cls.shop = cls.env['stock.location'].create({
            'name': 'Split Shop',
            'usage': 'internal',
            'location_id': cls.warehouse.view_location_id.id,
        })

    def _payload(self, name, kurti=25, bottom=20, splits=None, purchase=None,
                 set_quantity=1, kurti_per_set=1):
        return {
            'bundle_name': name,
            'bundle_price': 450,
            'location_id': self.stock.id,
            'location_splits': splits or [],
            'purchase': purchase,
            'sets': [{
                'mode': 'new', 'set_name': name + ' Set', 'set_price': 450,
                'quantity': set_quantity,
                'components': [
                    {
                        'role_name': 'Kurti', 'garment_name': name + ' Kurti',
                        'colour_value_id': self.red.id, 'size_value_id': self.m.id,
                        'price': 300, 'cost_price': 180.0,
                        'quantity': kurti_per_set, 'on_hand_qty': kurti,
                    },
                    {
                        'role_name': 'Bottom', 'garment_name': name + ' Bottom',
                        'colour_value_id': self.red.id, 'size_value_id': self.m.id,
                        'price': 150, 'cost_price': 120.0,
                        'quantity': 1, 'on_hand_qty': bottom,
                    },
                ],
            }],
        }

    def _create(self, payload):
        action = self.composer.composer_create(payload)
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        variants = bundle.member_set_ids.line_ids.product_id
        kurti = variants.filtered(lambda v: 'Kurti' in v.name)
        bottom = variants.filtered(lambda v: 'Bottom' in v.name)
        return bundle, kurti, bottom

    def _qty(self, variant, location):
        return self.composer.composer_stock_at_location([variant.id], location.id)[variant.id]['qty']

    def test_location_cascade_starts_at_the_warehouse(self):
        warehouses, locations = self.composer._cc_textile_composer_location_data()
        warehouse = next(w for w in warehouses if w['id'] == self.warehouse.id)
        self.assertEqual(warehouse['view_location_id'], self.warehouse.view_location_id.id)
        self.assertEqual(warehouse['lot_stock_id'], self.stock.id)
        first_level = {l['id'] for l in locations if l['parent_id'] == warehouse['view_location_id']}
        self.assertIn(self.stock.id, first_level)
        self.assertIn(self.godown.id, first_level, 'a godown next to WH/Stock must be offered')

    def test_split_puts_complete_bundles_in_each_location(self):
        # 25 kurtis + 20 bottoms = 20 complete bundles; 8 go to the godown,
        # 5 to the shop, the main location keeps 7 bundles + 5 loose kurtis.
        bundle, kurti, bottom = self._create(self._payload('SPA', splits=[
            {'location_id': self.godown.id, 'bundles': 8},
            {'location_id': self.shop.id, 'bundles': 5},
        ]))
        self.assertEqual((self._qty(kurti, self.godown), self._qty(bottom, self.godown)), (8, 8))
        self.assertEqual((self._qty(kurti, self.shop), self._qty(bottom, self.shop)), (5, 5))
        self.assertEqual((self._qty(kurti, self.stock), self._qty(bottom, self.stock)), (12, 7))
        self.assertEqual(bundle.product_id.with_context(location=self.godown.id).qty_available, 8)

    def test_pieces_per_bundle_follow_the_kit_quantities(self):
        # 2 sets per bundle, 2 kurtis per set: one bundle = 4 kurtis + 2 bottoms.
        bundle, kurti, bottom = self._create(self._payload(
            'SPQ', kurti=40, bottom=20, set_quantity=2, kurti_per_set=2,
            splits=[{'location_id': self.godown.id, 'bundles': 3}],
        ))
        per_bundle = self.composer._cc_textile_bundle_pieces_per_unit(bundle)
        self.assertEqual(per_bundle, {kurti.id: 4.0, bottom.id: 2.0})
        self.assertEqual((self._qty(kurti, self.godown), self._qty(bottom, self.godown)), (12, 6))
        self.assertEqual((self._qty(kurti, self.stock), self._qty(bottom, self.stock)), (28, 14))

    def test_split_needing_more_pieces_than_entered_is_refused(self):
        with self.assertRaisesRegex(UserError, 'Not enough'):
            self._create(self._payload('SPX', splits=[
                {'location_id': self.godown.id, 'bundles': 21},
            ]))

    def test_split_rows_are_checked(self):
        for splits in (
            [{'location_id': self.stock.id, 'bundles': 2}],            # the main location
            [{'location_id': self.godown.id, 'bundles': 2},
             {'location_id': self.godown.id, 'bundles': 1}],           # twice
            [{'location_id': self.godown.id, 'bundles': 1.5}],         # half a bundle
            [{'location_id': False, 'bundles': 2}],                    # no location
            [{'location_id': self.warehouse.view_location_id.id, 'bundles': 2}],  # not internal
        ):
            with self.subTest(splits=splits), self.assertRaises(UserError):
                self._create(self._payload('SPC', splits=splits))

    def test_without_split_everything_stays_in_the_main_location(self):
        _bundle, kurti, bottom = self._create(self._payload('SPN'))
        self.assertEqual((self._qty(kurti, self.stock), self._qty(bottom, self.stock)), (25, 20))
        self.assertEqual(self._qty(kurti, self.godown), 0)

    def test_purchase_split_receives_then_transfers(self):
        bundle, kurti, bottom = self._create(self._payload('SPP', splits=[
            {'location_id': self.godown.id, 'bundles': 4},
        ], purchase={
            'enabled': True, 'vendor_id': self.vendor.id,
            'granularity': 'bundle', 'bundle_qty': 10, 'bundle_price': 300.0,
        }))
        purchase_order = self.env['purchase.order'].search([('origin', '=', bundle.code)])
        self.assertEqual(purchase_order.order_line.product_qty, 10)
        self.assertEqual(set(purchase_order.picking_ids.mapped('state')), {'done'})
        self.assertEqual((self._qty(kurti, self.godown), self._qty(bottom, self.godown)), (4, 4))
        self.assertEqual((self._qty(kurti, self.stock), self._qty(bottom, self.stock)), (6, 6))
        transfer = self.env['stock.picking'].search([
            ('origin', '=', bundle.code), ('picking_type_code', '=', 'internal'),
        ])
        self.assertEqual(len(transfer), 1)
        self.assertEqual(transfer.state, 'done')
        self.assertEqual(transfer.location_dest_id, self.godown)

    def test_purchase_split_beyond_the_purchase_is_refused(self):
        with self.assertRaisesRegex(UserError, 'Not enough'):
            self._create(self._payload('SPR', splits=[
                {'location_id': self.godown.id, 'bundles': 11},
            ], purchase={
                'enabled': True, 'vendor_id': self.vendor.id,
                'granularity': 'bundle', 'bundle_qty': 10, 'bundle_price': 300.0,
            }))

    def test_edit_state_shows_stock_per_location(self):
        """Editing a split bundle shows every location, main one first."""
        bundle, kurti, bottom = self._create(self._payload(
            'SP Edit', kurti=25, bottom=20,
            splits=[{'location_id': self.godown.id, 'bundles': 6},
                    {'location_id': self.shop.id, 'bundles': 4}],
        ))
        # Last-used location elsewhere must not hide the bundle's stock.
        self.composer._cc_textile_composer_remember_location(self.shop)
        state = self.composer.composer_load({'bundle_id': bundle.id})['edit']
        rows = {row['location_id']: row for row in state['stock_by_location']}
        self.assertEqual(state['location_id'], self.stock.id)
        self.assertEqual((rows[self.stock.id]['bundles'], rows[self.stock.id]['pieces']), (10, 25))
        self.assertEqual((rows[self.godown.id]['bundles'], rows[self.godown.id]['pieces']), (6, 12))
        self.assertEqual((rows[self.shop.id]['bundles'], rows[self.shop.id]['pieces']), (4, 8))
        on_hand = {c['variant_id']: c['on_hand_qty'] for c in state['sets'][0]['components']}
        self.assertEqual(on_hand, {kurti.id: 15, bottom.id: 10})
