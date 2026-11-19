from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleComposerDesign(TransactionCase):
    """Design number: save, duplicate check, rename in place, copy state."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env['cc.textile.bundle.composer']
        cls.colour = cls.env['product.attribute'].create({
            'name': 'DN Colour',
            'display_type': 'color',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [
                Command.create({'name': 'DN Red'}),
                Command.create({'name': 'DN Blue'}),
            ],
        })
        cls.size = cls.env['product.attribute'].create({
            'name': 'Size',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'DN M'})],
        })
        cls.red = cls.colour.value_ids.filtered(lambda v: v.name == 'DN Red')
        cls.blue = cls.colour.value_ids.filtered(lambda v: v.name == 'DN Blue')
        cls.m = cls.size.value_ids[:1]
        warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1
        )
        cls.rack = cls.env['stock.location'].create({
            'name': 'DN Rack',
            'usage': 'internal',
            'location_id': warehouse.lot_stock_id.id,
        })

    def _component(self, name, colour, on_hand=10):
        return {
            'role_name': 'Kurti',
            'garment_name': name,
            'colour_value_id': colour.id,
            'size_value_id': self.m.id,
            'price': 200.0,
            'cost_price': 100.0,
            'quantity': 1,
            'on_hand_qty': on_hand,
        }

    def _payload(self, design, colour=None, design_no=None):
        colour = colour or self.red
        payload = {
            'bundle_name': 'Design %s' % design,
            'bundle_price': 700,
            'location_id': self.rack.id,
            'sets': [{
                'mode': 'new', 'set_name': 'Set %s' % design, 'set_price': 700,
                'quantity': 1,
                'components': [
                    self._component('Kurti %s' % design, colour),
                    dict(self._component('Bottom %s' % design, colour), role_name='Bottom'),
                ],
            }],
        }
        if design_no is not None:
            payload['design_no'] = design_no
        return payload

    def _create(self, payload):
        action = self.composer.composer_create(payload)
        return self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id

    def _set_of(self, bundle):
        return bundle.line_ids.product_id.product_tmpl_id.cc_textile_bundle_id

    def test_create_stores_design_no(self):
        bundle = self._create(self._payload('7101', design_no=' 7101 '))
        self.assertEqual(bundle.design_no, '7101')
        self.assertEqual(self._set_of(bundle).design_no, '7101')
        derived = self._create(self._payload('7102'))
        self.assertEqual(derived.design_no, '7102')
        self.assertEqual(self._set_of(derived).design_no, '7102')
        state = self.composer.composer_load({'bundle_id': derived.id})['edit']
        self.assertEqual(state['design_no'], '7102')

    def test_check_design(self):
        bundle = self._create(self._payload('7201'))
        found = self.composer.composer_check_design('7201')
        self.assertIn(bundle.id, [b['id'] for b in found['bundles']])
        self.assertTrue(any(g['name'] == 'Kurti 7201' for g in found['garments']))
        own = self.composer.composer_check_design('7201', bundle.id)
        self.assertFalse(own['bundles'])
        self.assertFalse(own['garments'])
        self.assertFalse(own['shared_bundles'])
        blank = self.composer.composer_check_design('  ')
        self.assertEqual(
            (blank['bundles'], blank['garments'], blank['shared_bundles']), ([], [], [])
        )
        # Another bundle reusing the first one's set.
        other = self._create({
            'bundle_name': 'Design 7299', 'bundle_price': 1, 'location_id': self.rack.id,
            'sets': [{'mode': 'existing', 'existing_set_id': self._set_of(bundle).id,
                      'quantity': 1}],
        })
        shared = self.composer.composer_check_design('7201', bundle.id)['shared_bundles']
        self.assertEqual([b['id'] for b in shared], [other.id])

    def _stock(self, bundle):
        variants = self._set_of(bundle).line_ids.product_id
        res = self.composer.composer_stock_at_location(variants.ids, self.rack.id)
        return {vid: res[vid]['qty'] for vid in variants.ids}

    def test_rename_in_place(self):
        bundle = self._create(self._payload('7301'))
        before_stock = self._stock(bundle)
        state = self.composer.composer_load({'bundle_id': bundle.id})['edit']
        state['design_no'] = '7302'
        state['bundle_name'] = 'Design 7301'
        templates = self.env['product.template'].search_count([])
        variants = self.env['product.product'].search_count([])
        self.composer.composer_update(bundle.id, state)
        self.assertEqual(self.env['product.template'].search_count([]), templates)
        self.assertEqual(self.env['product.product'].search_count([]), variants)
        self.assertEqual(bundle.name, 'Design 7302')
        self.assertEqual(bundle.product_tmpl_id.name, 'Design 7302')
        self.assertEqual(bundle.design_no, '7302')
        set_kit = self._set_of(bundle)
        self.assertEqual(set_kit.name, 'Set 7302')
        self.assertEqual(set_kit.design_no, '7302')
        names = set(set_kit.line_ids.product_id.product_tmpl_id.mapped('name'))
        self.assertEqual(names, {'Kurti 7302', 'Bottom 7302'})
        self.assertEqual(self._stock(bundle), before_stock)

    def test_rename_to_existing_design_blocked(self):
        bundle = self._create(self._payload('7401'))
        self._create(self._payload('7402'))
        state = self.composer.composer_load({'bundle_id': bundle.id})['edit']
        state['design_no'] = '7402'
        with self.assertRaises(UserError):
            self.composer.composer_update(bundle.id, state)

    def test_copy_from_bundle(self):
        bundle = self._create(self._payload('7501'))
        copy = self.composer.composer_load({'copy_from_bundle_id': bundle.id})['copy']
        self.assertTrue(copy)
        self.assertNotIn('bundle_id', copy)
        self.assertEqual(copy['design_no'], '7501')
        for set_row in copy['sets']:
            self.assertEqual(set_row['mode'], 'new')
            self.assertFalse(set_row['set_bundle_id'])
            for comp in set_row['components']:
                self.assertFalse(comp['variant_id'])
                self.assertTrue(comp['garment_tmpl_id'])
        garment = self.env['product.template'].search([('name', '=', 'Kurti 7501')])
        garment_variants = len(garment.product_variant_ids)
        payload = self._payload('7501', colour=self.blue)
        payload['bundle_name'] = 'Design 7501 Blue'
        payload['sets'][0]['set_name'] = 'Set 7501 Blue'
        for comp, src in zip(payload['sets'][0]['components'], copy['sets'][0]['components']):
            comp['garment_tmpl_id'] = src['garment_tmpl_id']
        self._create(payload)
        garment = self.env['product.template'].search([('name', '=', 'Kurti 7501')])
        self.assertEqual(len(garment), 1)
        self.assertEqual(len(garment.product_variant_ids), garment_variants + 1)

    def test_rename_keeps_other_design_of_shared_bundle(self):
        bundle = self._create(self._payload('7601'))
        set_kit = self._set_of(bundle)
        other = self._create({
            'bundle_name': 'Design 7699', 'bundle_price': 1, 'location_id': self.rack.id,
            'sets': [{'mode': 'existing', 'existing_set_id': set_kit.id, 'quantity': 1}],
        })
        self.assertEqual(other.design_no, '7699')
        state = self.composer.composer_load({'bundle_id': bundle.id})['edit']
        state['design_no'] = '7602'
        self.composer.composer_update(bundle.id, state)
        self.assertEqual(bundle.design_no, '7602')
        self.assertEqual(set_kit.name, 'Set 7602')
        self.assertEqual(set_kit.design_no, '7602')
        self.assertEqual(other.name, 'Design 7699')
        self.assertEqual(other.design_no, '7699')
