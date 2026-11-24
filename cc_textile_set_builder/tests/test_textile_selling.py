from odoo.fields import Command
from odoo.tests import Form, TransactionCase, tagged


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileSelling(TransactionCase):
    """Duplicate guards, colours/sizes on bundles, per-piece selling, bill rows."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env['cc.textile.bundle.composer']
        cls.colour = cls.env['product.attribute'].create({
            'name': 'TS Colour', 'display_type': 'color', 'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'TS Pink'}), Command.create({'name': 'TS Blue'})],
        })
        cls.size = cls.env['product.attribute'].create({
            'name': 'Size', 'create_variant': 'always', 'sequence': -100,
            'value_ids': [
                Command.create({'name': 'TS M', 'sequence': 1}),
                Command.create({'name': 'TS L', 'sequence': 2}),
                Command.create({'name': 'TS XL', 'sequence': 3}),
            ],
        })
        cls.pink, cls.blue = cls.colour.value_ids
        cls.m, cls.l, cls.xl = cls.size.value_ids
        cls.suit = cls.env['cc.textile.bundle.template'].create({'name': 'TS 3pcs suit set', 'hsn_code': '6204'})
        cls.partner = cls.env['res.partner'].create({'name': 'TS Customer'})

    def _set(self, design, colour, size, kurti_qty=1):
        return {
            'mode': 'new', 'set_name': 'Set %s %s %s' % (design, size.name, colour.name),
            'set_price': 250, 'quantity': 1, 'template_id': self.suit.id,
            'components': [
                {'role_name': 'Kurti', 'garment_name': 'Kurti %s' % design,
                 'colour_value_id': colour.id, 'size_value_id': size.id,
                 'price': 150, 'quantity': kurti_qty, 'on_hand_qty': 10},
                {'role_name': 'Dupatta', 'garment_name': 'Dupatta %s' % design,
                 'colour_value_id': colour.id, 'price': 100, 'quantity': 1, 'on_hand_qty': 10},
            ],
        }

    def _build(self, design, sets):
        action = self.composer.composer_create({
            'bundle_name': 'Design %s' % design, 'design_no': design,
            'bundle_price': 250 * len(sets), 'sets': sets,
        })
        return self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id

    # ------------------------------------------------------------------
    def test_colours_sizes_and_range(self):
        bundle = self._build('TS1', [
            self._set('TS1', self.pink, self.m), self._set('TS1', self.blue, self.l),
            self._set('TS1', self.pink, self.xl),
        ])
        self.assertEqual(bundle.size_names, 'TS M, TS L, TS XL')
        self.assertEqual(bundle.size_range, 'TS M to TS XL')
        self.assertEqual(bundle.colour_names, 'TS Pink, TS Blue')
        if 'l10n_in_hsn_code' in bundle.product_tmpl_id._fields:
            self.assertEqual(bundle.product_tmpl_id.l10n_in_hsn_code, '6204')

    def test_identical_set_is_reused_not_duplicated(self):
        first = self._build('TS2', [self._set('TS2', self.pink, self.m)])
        second = self._build('TS2', [self._set('TS2', self.pink, self.m), self._set('TS2', self.blue, self.m)])
        self.assertIn(first.member_set_ids, second.member_set_ids)
        # A different set price is a different set.
        other = self._set('TS2', self.pink, self.m)
        other['set_price'] = 300
        third = self._build('TS2', [other])
        self.assertNotEqual(third.member_set_ids, first.member_set_ids)

    def test_duplicate_bundle_is_detected(self):
        bundle = self._build('TS3', [self._set('TS3', self.pink, self.m)])
        set_kit = bundle.member_set_ids
        components = [[line.product_id.id, line.quantity] for line in set_kit.line_ids]
        found = self.composer.composer_check_duplicate([{'components': components, 'quantity': 1}])
        self.assertEqual([row['id'] for row in found], [bundle.id])
        self.assertFalse(self.composer.composer_check_duplicate(
            [{'components': components, 'quantity': 2}]))
        self.assertFalse(self.composer.composer_check_duplicate(
            [{'components': components, 'quantity': 1}], bundle_id=bundle.id))

    def test_archiving_bundle_takes_product_and_unused_sets_offline(self):
        keep = self._build('TS4', [self._set('TS4', self.pink, self.m)])
        twin = self._build('TS4B', [self._set('TS4B', self.blue, self.m)])
        twin.active = False
        self.assertFalse(twin.product_tmpl_id.active)
        self.assertFalse(twin.member_set_ids.active)
        self.assertFalse(twin.member_set_ids.product_tmpl_id.active)
        self.assertTrue(keep.product_tmpl_id.active)
        twin.active = True
        self.assertTrue(twin.product_tmpl_id.active)
        # Archiving from the product side archives the bundle too.
        keep.product_tmpl_id.active = False
        self.assertFalse(keep.active)

    def test_shared_set_stays_active_when_one_bundle_is_archived(self):
        first = self._build('TS5', [self._set('TS5', self.pink, self.m)])
        second = self._build('TS5', [self._set('TS5', self.pink, self.m), self._set('TS5', self.blue, self.m)])
        first.active = False
        self.assertTrue(first.member_set_ids.active, 'still used by an active bundle')
        self.assertTrue(second.product_tmpl_id.active)

    def test_order_line_pieces_and_price_per_piece(self):
        bundle = self._build('TS6', [
            self._set('TS6', self.pink, self.m), self._set('TS6', self.blue, self.m),
            self._set('TS6', self.pink, self.l), self._set('TS6', self.blue, self.l, kurti_qty=2),
        ])
        self.assertEqual(bundle._cc_textile_piece_count(), 5.0, '3 suits + 1 set of 2 kurtis')
        order = self.env['sale.order'].create({'partner_id': self.partner.id, 'order_line': [
            Command.create({'product_id': bundle.product_id.id, 'product_uom_qty': 2, 'price_unit': 1000}),
        ]})
        line = order.order_line
        self.assertTrue(order.cc_textile_has_kit_lines)
        self.assertEqual((line.cc_textile_pcs_per_unit, line.cc_textile_pcs_qty), (5.0, 10.0))
        self.assertEqual(line.cc_textile_price_per_pc, 200.0)
        line.cc_textile_price_per_pc = 180
        self.assertEqual(line.price_unit, 900.0)
        with Form(order) as form:
            with form.order_line.edit(0) as row:
                row.cc_textile_price_per_pc = 150
            self.assertEqual(form.order_line._records[0]['price_unit'], 750.0)
        self.assertEqual(line.price_unit, 750.0)
        self.assertEqual(line.cc_textile_design_no, 'TS6')

    def test_bill_row(self):
        bundle = self._build('TS7', [
            self._set('TS7', self.pink, self.m), self._set('TS7', self.blue, self.l),
            self._set('TS7', self.pink, self.xl), self._set('TS7', self.blue, self.xl),
        ])
        row = self.env['cc.textile.bundle']._cc_textile_doc_row(bundle.product_id, 2, 2000.0)
        self.assertEqual(row['description'], 'TS 3pcs suit set')
        self.assertEqual(row['design_no'], 'TS7')
        self.assertEqual(row['size'], 'TS M to TS XL')
        self.assertEqual((row['pcs'], row['rate']), (8.0, 250.0))

    def test_kit_attrs_only_in_order_line_context(self):
        bundle = self._build('TS8', [self._set('TS8', self.pink, self.m)])
        template = bundle.product_tmpl_id
        self.assertEqual(template.display_name, 'Design TS8')
        self.assertEqual(
            template.with_context(cc_textile_kit_attrs=True).display_name,
            'Design TS8 · TS M · TS Pink',
        )
