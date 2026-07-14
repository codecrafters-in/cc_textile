from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleComposerPurchase(TransactionCase):
    """Purchase toggle: stock arrives via a confirmed + received PO."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env['cc.textile.bundle.composer']
        cls.vendor = cls.env['res.partner'].create({
            'name': 'CCBC Vendor', 'is_company': True, 'supplier_rank': 1,
        })
        cls.colour = cls.env['product.attribute'].create({
            'name': 'PO Colour',
            'display_type': 'color',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'PO Red'})],
        })
        cls.size = cls.env['product.attribute'].create({
            'name': 'Size',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'PO M'})],
        })
        cls.red = cls.colour.value_ids[:1]
        cls.m = cls.size.value_ids[:1]
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1
        )
        cls.rack = cls.env['stock.location'].create({
            'name': 'PO Rack',
            'usage': 'internal',
            'location_id': cls.warehouse.lot_stock_id.id,
        })

    def _payload(self, name, purchase=None, on_hand=12, cost=180.0):
        return {
            'bundle_name': name,
            'bundle_price': 450,
            'location_id': self.rack.id,
            'purchase': purchase,
            'sets': [{
                'mode': 'new', 'set_name': name + ' Set', 'set_price': 450, 'quantity': 1,
                'components': [
                    {
                        'role_name': 'Kurti',
                        'garment_name': name + ' Kurti',
                        'colour_value_id': self.red.id,
                        'size_value_id': self.m.id,
                        'price': 300, 'cost_price': cost,
                        'quantity': 1, 'on_hand_qty': on_hand,
                    },
                    {
                        'role_name': 'Bottom',
                        'garment_name': name + ' Bottom',
                        'colour_value_id': self.red.id,
                        'size_value_id': self.m.id,
                        'price': 150, 'cost_price': 120.0,
                        'quantity': 1, 'on_hand_qty': on_hand,
                    },
                ],
            }],
        }

    def test_purchase_flow_creates_confirms_and_receives(self):
        payload = self._payload('POF', purchase={
            'enabled': True,
            'vendor_id': self.vendor.id,
            'date': '2026-07-01',
            'ref': 'INV-12456',
        })
        action = self.composer.composer_create(payload)
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id

        purchase_order = self.env['purchase.order'].search([('origin', '=', bundle.code)])
        self.assertEqual(len(purchase_order), 1)
        self.assertEqual(purchase_order.partner_id, self.vendor)
        self.assertEqual(purchase_order.partner_ref, 'INV-12456')
        self.assertEqual(purchase_order.state, 'purchase')
        self.assertEqual(len(purchase_order.order_line), 2)

        variants = bundle.member_set_ids.line_ids.product_id
        kurti = variants.filtered(lambda v: 'Kurti' in v.name)
        kurti_line = purchase_order.order_line.filtered(lambda l: l.product_id == kurti)
        self.assertEqual(kurti_line.price_unit, 180.0)
        self.assertEqual(kurti_line.product_qty, 12)

        # Receipt validated straight into the rack.
        self.assertTrue(purchase_order.picking_ids)
        self.assertEqual(set(purchase_order.picking_ids.mapped('state')), {'done'})
        for variant in variants:
            stock = self.composer.composer_stock_at_location([variant.id], self.rack.id)
            self.assertEqual(stock[variant.id]['qty'], 12)

        # Costs written; vendor bill still pending.
        self.assertEqual(kurti.standard_price, 180.0)
        self.assertEqual(purchase_order.invoice_status, 'to invoice')
        self.assertFalse(purchase_order.invoice_ids)

    def test_purchase_requires_vendor_and_quantities(self):
        with self.assertRaises(UserError):
            self.composer.composer_create(self._payload('POV', purchase={
                'enabled': True, 'vendor_id': False,
            }))
        with self.assertRaises(UserError):
            self.composer.composer_create(self._payload('POQ', purchase={
                'enabled': True, 'vendor_id': self.vendor.id,
            }, on_hand=''))

    def test_purchase_off_uses_plain_adjustment(self):
        action = self.composer.composer_create(
            self._payload('POA', purchase={'enabled': False})
        )
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        self.assertFalse(self.env['purchase.order'].search([('origin', '=', bundle.code)]))
        variant = bundle.member_set_ids.line_ids.product_id[:1]
        stock = self.composer.composer_stock_at_location([variant.id], self.rack.id)
        self.assertEqual(stock[variant.id]['qty'], 12)

    def test_purchase_bundle_granularity_explodes_on_receipt(self):
        # PO carries ONE line: the bundle kit. Receiving it explodes through
        # the phantom BoM chain, so the pieces land at the rack (5 bundles x
        # 1 set x 1 pc each) and the entered on-hand is ignored for stock.
        payload = self._payload('POB', purchase={
            'enabled': True,
            'vendor_id': self.vendor.id,
            'granularity': 'bundle',
            'bundle_qty': 5,
            'bundle_price': 300.0,
        })
        action = self.composer.composer_create(payload)
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        purchase_order = self.env['purchase.order'].search([('origin', '=', bundle.code)])

        self.assertEqual(len(purchase_order.order_line), 1)
        self.assertEqual(purchase_order.order_line.product_id, bundle.product_id)
        self.assertEqual(purchase_order.order_line.product_qty, 5)
        self.assertEqual(purchase_order.order_line.price_unit, 300.0)
        self.assertEqual(set(purchase_order.picking_ids.mapped('state')), {'done'})
        for variant in bundle.member_set_ids.line_ids.product_id:
            stock = self.composer.composer_stock_at_location([variant.id], self.rack.id)
            self.assertEqual(stock[variant.id]['qty'], 5,
                             'stock must come from the kit explosion only')

    def test_purchase_set_granularity(self):
        payload = self._payload('POS', purchase={
            'enabled': True,
            'vendor_id': self.vendor.id,
            'granularity': 'set',
            'set_lines': [{'index': 0, 'qty': 4, 'price': 250.0}],
        })
        action = self.composer.composer_create(payload)
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        purchase_order = self.env['purchase.order'].search([('origin', '=', bundle.code)])
        set_kit = bundle.member_set_ids

        self.assertEqual(len(purchase_order.order_line), 1)
        self.assertEqual(purchase_order.order_line.product_id, set_kit.product_id)
        self.assertEqual(purchase_order.order_line.product_qty, 4)
        self.assertEqual(purchase_order.order_line.price_unit, 250.0)
        self.assertEqual(set(purchase_order.picking_ids.mapped('state')), {'done'})
        for variant in set_kit.line_ids.product_id:
            stock = self.composer.composer_stock_at_location([variant.id], self.rack.id)
            self.assertEqual(stock[variant.id]['qty'], 4)

    def test_two_step_reception_lands_at_leaf(self):
        # In Odoo 19 the second reception step is a push rule from Input; since
        # the receipt is retargeted straight to the rack the push never fires.
        # The invariant: goods at the rack, nothing stranded at Input, and no
        # open move left behind (pre-generated chained moves get cancelled).
        self.warehouse.reception_steps = 'two_steps'
        payload = self._payload('PO2', purchase={
            'enabled': True, 'vendor_id': self.vendor.id,
        })
        action = self.composer.composer_create(payload)
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        purchase_order = self.env['purchase.order'].search([('origin', '=', bundle.code)])

        receipt = purchase_order.picking_ids.filtered(lambda p: p.state == 'done')
        self.assertTrue(receipt)
        variants = bundle.member_set_ids.line_ids.product_id
        for variant in variants:
            stock = self.composer.composer_stock_at_location([variant.id], self.rack.id)
            self.assertEqual(stock[variant.id]['qty'], 12)
            at_input = self.composer.composer_stock_at_location(
                [variant.id], self.warehouse.wh_input_stock_loc_id.id
            )
            self.assertEqual(at_input[variant.id]['qty'], 0,
                             'nothing may stay stranded at the input location')
        leftovers = self.env['stock.move'].search([
            ('product_id', 'in', variants.ids),
            ('state', 'not in', ('done', 'cancel')),
        ])
        self.assertFalse(leftovers, 'no internal transfer may be left open')
