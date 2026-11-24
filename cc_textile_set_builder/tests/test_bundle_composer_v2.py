from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleComposerV2(TransactionCase):
    """Composer v2 backend: templates, drafts, chosen stock location, costs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env['cc.textile.bundle.composer']
        cls.colour = cls.env['product.attribute'].create({
            'name': 'V2 Colour',
            'display_type': 'color',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'V2 Red'})],
        })
        cls.size = cls.env['product.attribute'].create({
            'name': 'Size',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'V2 M'})],
        })
        cls.red = cls.colour.value_ids[:1]
        cls.m = cls.size.value_ids[:1]
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1
        )
        cls.rack = cls.env['stock.location'].create({
            'name': 'V2 Rack A2',
            'usage': 'internal',
            'location_id': cls.warehouse.lot_stock_id.id,
        })

    def _payload(self, bundle_name, on_hand=10, cost=240.0, location=None):
        return {
            'bundle_name': bundle_name,
            'bundle_price': 900,
            'location_id': location.id if location else False,
            'sets': [{
                'mode': 'new', 'set_name': bundle_name + ' Set', 'set_price': 900,
                'quantity': 1,
                'components': [{
                    'role_name': 'Kurti',
                    'garment_name': bundle_name + ' Kurti',
                    'colour_value_id': self.red.id,
                    'size_value_id': self.m.id,
                    'price': 450,
                    'cost_price': cost,
                    'quantity': 1,
                    'on_hand_qty': on_hand,
                }],
            }],
        }

    def test_seed_templates_idempotent(self):
        Template = self.env['cc.textile.bundle.template']
        Template._cc_textile_seed_default_templates()
        first_count = Template.with_context(active_test=False).search_count([])
        standard = Template.search([('name', '=', 'Standard 3 Piece')])
        self.assertEqual(len(standard), 1)
        self.assertEqual(
            standard.line_ids.mapped('role_categ_id.name'),
            ['Kurti', 'Bottom', 'Dupatta'],
        )
        Template._cc_textile_seed_default_templates()
        self.assertEqual(
            Template.with_context(active_test=False).search_count([]), first_count,
            'seeding twice must not duplicate templates',
        )

    def test_save_template_reuses_role_categories(self):
        category_count = self.env['product.category'].search_count([('name', '=', 'Kurti')])
        template = self.composer.composer_save_template('V2 Combo', [
            {'role_name': 'Kurti', 'default_qty': 2},
            {'role_name': 'V2 Brand New Role', 'default_qty': 1},
        ])
        self.assertEqual(template['name'], 'V2 Combo')
        self.assertEqual(len(template['lines']), 2)
        self.assertEqual(
            self.env['product.category'].search_count([('name', '=', 'Kurti')]),
            max(category_count, 1),
            'existing role category must be reused, not duplicated',
        )
        self.assertTrue(
            self.env['product.category'].search([('name', '=', 'V2 Brand New Role')])
        )
        with self.assertRaises(UserError):
            self.composer.composer_save_template('V2 Combo', [
                {'role_name': 'Kurti', 'default_qty': 1},
            ])

    def test_create_with_explicit_location(self):
        action = self.composer.composer_create(self._payload('V2 Loc', location=self.rack))
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        variant = bundle.member_set_ids.line_ids.product_id
        quants = self.env['stock.quant'].search([
            ('product_id', '=', variant.id),
            ('location_id', '=', self.rack.id),
        ])
        self.assertEqual(sum(quants.mapped('quantity')), 10,
                         'stock must land at the exact chosen rack location')
        stock = self.composer.composer_stock_at_location([variant.id], self.rack.id)
        self.assertEqual(stock[variant.id]['qty'], 10)
        parent_stock = self.composer.composer_stock_at_location(
            [variant.id], self.warehouse.lot_stock_id.id
        )
        self.assertEqual(parent_stock[variant.id]['qty'], 0,
                         'exact-location read must exclude child locations')
        summary = self.composer.composer_location_summary(self.rack.id)
        self.assertEqual(summary['product_count'], 1)
        self.assertEqual(summary['total_qty'], 10)

    def test_cost_price_sets_standard_price(self):
        action = self.composer.composer_create(self._payload('V2 Cost', cost=240.0))
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        variant = bundle.member_set_ids.line_ids.product_id
        self.assertEqual(variant.standard_price, 240.0)

    def test_default_location_fallback_unchanged(self):
        # No location in the payload -> old behaviour (warehouse stock location).
        action = self.composer.composer_create(self._payload('V2 Default'))
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        variant = bundle.member_set_ids.line_ids.product_id
        self.assertEqual(variant.qty_available, 10)

    def test_on_hand_sums_across_sets(self):
        # The same variant in several sets: each row is that set's stock
        # contribution, so the totals ADD UP (10 + 20 = 30), they don't max out.
        component = {
            'role_name': 'Dupatta',
            'garment_name': 'V2 Sum Dupatta',
            'colour_value_id': self.red.id,
            'size_value_id': self.m.id,
            'price': 100,
            'quantity': 1,
        }
        self.composer.composer_create({
            'bundle_name': 'V2 Sum',
            'bundle_price': 200,
            'location_id': self.rack.id,
            'sets': [
                {'mode': 'new', 'set_name': 'V2 Sum A', 'set_price': 100, 'quantity': 1,
                 'components': [dict(component, on_hand_qty=10)]},
                {'mode': 'new', 'set_name': 'V2 Sum B', 'set_price': 100, 'quantity': 1,
                 'components': [dict(component, on_hand_qty=20)]},
            ],
        })
        dupatta = self.env['product.template'].search([('name', '=', 'V2 Sum Dupatta')])
        stock = self.composer.composer_stock_at_location(
            [dupatta.product_variant_id.id], self.rack.id
        )
        self.assertEqual(stock[dupatta.product_variant_id.id]['qty'], 30)

    def test_draft_lifecycle(self):
        snapshot = {'v': 2, 'bundle': {'name': 'V2 Draft Bundle'}, 'sets': []}
        result = self.composer.composer_draft_save(snapshot)
        draft = self.env['cc.textile.bundle.composer.draft'].browse(result['draft_id'])
        self.assertEqual(draft.name, 'V2 Draft Bundle')
        self.assertEqual(draft.state, 'draft')

        loaded = self.composer.composer_load({'draft_id': draft.id})
        self.assertEqual(loaded['draft']['payload']['bundle']['name'], 'V2 Draft Bundle')

        payload = self._payload('V2 From Draft')
        payload['draft_id'] = draft.id
        action = self.composer.composer_create(payload)
        bundle = self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id
        self.assertEqual(draft.state, 'done')
        self.assertEqual(draft.bundle_id, bundle)

        other = self.composer.composer_draft_save({'v': 2, 'bundle': {}, 'sets': []})
        self.composer.composer_draft_delete(other['draft_id'])
        self.assertFalse(
            self.env['cc.textile.bundle.composer.draft'].browse(other['draft_id']).exists()
        )

    def test_composer_load_v2_payload(self):
        data = self.composer.composer_load()
        self.assertIn('templates', data)
        self.assertIn('warehouses', data)
        self.assertIn('locations', data)
        self.assertTrue(data['default_location_id'])
        rack_entry = [loc for loc in data['locations'] if loc['id'] == self.rack.id]
        self.assertTrue(rack_entry)
        self.assertEqual(rack_entry[0]['parent_id'], self.warehouse.lot_stock_id.id)
