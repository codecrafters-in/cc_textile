from odoo.fields import Command
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleComposer(TransactionCase):
    """End-to-end coverage for the top-down bundle composer.

    Builds a bundle of two sets from garment variants and asserts the two-level
    phantom-BoM kit chain, the resolve-or-create-variant behaviour and that
    on-hand stock lands on the underlying garments.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env['cc.textile.bundle.composer']
        # Sequence -100 guarantees these win the composer's axis-attribute lookup.
        cls.colour = cls.env['product.attribute'].create({
            'name': 'CCBC Colour',
            'display_type': 'color',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [
                Command.create({'name': 'CCBC Red'}),
                Command.create({'name': 'CCBC Blue'}),
            ],
        })
        cls.size = cls.env['product.attribute'].create({
            'name': 'Size',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [
                Command.create({'name': 'CCBC M'}),
                Command.create({'name': 'CCBC L'}),
            ],
        })
        cls.red = cls.colour.value_ids.filtered(lambda v: v.name == 'CCBC Red')
        cls.blue = cls.colour.value_ids.filtered(lambda v: v.name == 'CCBC Blue')
        cls.m = cls.size.value_ids.filtered(lambda v: v.name == 'CCBC M')
        cls.l = cls.size.value_ids.filtered(lambda v: v.name == 'CCBC L')

        # Kurti & Bottom carry the full Red/Blue x M/L matrix.
        cls.kurti = cls._garment('CCBC Kurti', cls.red | cls.blue, cls.m | cls.l)
        cls.bottom = cls._garment('CCBC Bottom', cls.red | cls.blue, cls.m | cls.l)
        # Dupatta starts with size M only -> exercises the add-variant path for L.
        cls.dupatta = cls._garment('CCBC Dupatta', cls.red | cls.blue, cls.m)

    @classmethod
    def _garment(cls, name, colours, sizes):
        return cls.env['product.template'].create({
            'name': name,
            'type': 'consu',
            'is_storable': True,
            'attribute_line_ids': [
                Command.create({
                    'attribute_id': cls.colour.id,
                    'value_ids': [Command.set(colours.ids)],
                }),
                Command.create({
                    'attribute_id': cls.size.id,
                    'value_ids': [Command.set(sizes.ids)],
                }),
            ],
        })

    def _component(self, garment, colour, size, on_hand):
        return {
            'role_name': garment.name,
            'garment_tmpl_id': garment.id,
            'colour_value_id': colour.id,
            'size_value_id': size.id,
            'price': 100,
            'quantity': 1,
            'on_hand_qty': on_hand,
        }

    def _variant(self, template, colour, size):
        return template.product_variant_ids.filtered(
            lambda v: {colour.id, size.id} <= set(
                v.product_template_attribute_value_ids.product_attribute_value_id.ids
            )
        )[:1]

    def test_compose_bundle_two_level_kit(self):
        dupatta_variants_before = len(self.dupatta.product_variant_ids)

        payload = {
            'bundle_name': 'CCBC Catalog Red',
            'bundle_price': 9000,
            'sets': [
                {
                    'mode': 'new', 'set_name': 'CCBC Red M', 'set_price': 2800, 'quantity': 1,
                    'components': [
                        self._component(self.kurti, self.red, self.m, 10),
                        self._component(self.bottom, self.red, self.m, 8),
                        self._component(self.dupatta, self.red, self.m, 6),
                    ],
                },
                {
                    'mode': 'new', 'set_name': 'CCBC Red L', 'set_price': 2800, 'quantity': 1,
                    'components': [
                        self._component(self.kurti, self.red, self.l, 5),
                        self._component(self.bottom, self.red, self.l, 5),
                        # Dupatta size L does not exist yet -> composer must add it.
                        self._component(self.dupatta, self.red, self.l, 5),
                    ],
                },
            ],
        }

        action = self.composer.composer_create(payload)
        bundle_tmpl = self.env['product.template'].browse(action['res_id'])
        bundle = bundle_tmpl.cc_textile_bundle_id

        # Bundle is a phantom-BoM kit of kind 'bundle'.
        self.assertTrue(bundle)
        self.assertEqual(bundle.kind, 'bundle')
        self.assertEqual(bundle_tmpl.type, 'consu')
        self.assertEqual(bundle.bom_id.type, 'phantom')

        # Two member sets, both phantom kits of three garment variants each.
        sets = bundle.member_set_ids
        self.assertEqual(len(sets), 2)
        self.assertEqual(set(sets.mapped('kind')), {'set'})
        for textile_set in sets:
            self.assertEqual(textile_set.bom_id.type, 'phantom')
            self.assertEqual(len(textile_set.bom_id.bom_line_ids), 3)

        # The bundle BoM lines are exactly the set kit products (kit of kits).
        self.assertEqual(
            set(bundle.bom_id.bom_line_ids.product_id.ids),
            set(sets.mapped('product_id').ids),
        )

        # Bundle and every set kit are purchasable (buying explodes to the pieces).
        self.assertTrue(bundle_tmpl.purchase_ok)
        self.assertTrue(all(sets.mapped('product_tmpl_id.purchase_ok')))

        # A new Dupatta Red/L variant was added to the SAME garment (no duplicate product).
        self.assertGreater(len(self.dupatta.product_variant_ids), dupatta_variants_before)
        self.assertTrue(self._variant(self.dupatta, self.red, self.l))

        # On-hand was applied to the underlying garment variants.
        self.assertEqual(self._variant(self.kurti, self.red, self.m).qty_available, 10)
        self.assertEqual(self._variant(self.bottom, self.red, self.m).qty_available, 8)
        self.assertEqual(self._variant(self.dupatta, self.red, self.m).qty_available, 6)

    def _named(self, role, garment_name, colour_name, size_name, price):
        return {
            'role_name': role,
            'garment_name': garment_name,
            'colour_name': colour_name,
            'size_name': size_name,
            'price': price,
            'quantity': 1,
            'on_hand_qty': '',
        }

    def test_compose_by_names_creates_garments_once(self):
        # Same garment name in both sets (only the size differs) -> ONE product,
        # two size variants; price + role-category captured once.
        payload = {
            'bundle_name': 'CCBC Names Bundle',
            'bundle_price': 1800,
            'sets': [
                {
                    'mode': 'new', 'set_name': 'CCBC Names M', 'set_price': 900, 'quantity': 1,
                    'components': [
                        self._named('Kurti Role', 'ZZ Kurti', 'ZZ Red', 'ZZ M', 450),
                        self._named('Bottom Role', 'ZZ Bottom', 'ZZ Red', 'ZZ M', 300),
                        self._named('Dupatta Role', 'ZZ Dupatta', 'ZZ Red', 'ZZ M', 150),
                    ],
                },
                {
                    'mode': 'new', 'set_name': 'CCBC Names L', 'set_price': 900, 'quantity': 1,
                    'components': [
                        self._named('Kurti Role', 'ZZ Kurti', 'ZZ Red', 'ZZ L', 450),
                        self._named('Bottom Role', 'ZZ Bottom', 'ZZ Red', 'ZZ L', 300),
                        self._named('Dupatta Role', 'ZZ Dupatta', 'ZZ Red', 'ZZ L', 150),
                    ],
                },
            ],
        }
        self.composer.composer_create(payload)

        kurti = self.env['product.template'].search([('name', '=', 'ZZ Kurti')])
        self.assertEqual(len(kurti), 1, 'same garment name must create exactly one product')
        self.assertEqual(len(kurti.product_variant_ids), 2, 'one Red colour, two sizes -> 2 variants')
        self.assertEqual(kurti.list_price, 450)
        self.assertEqual(kurti.categ_id.name, 'Kurti Role')

        # Colour/size values were created on the canonical axis attributes.
        self.assertTrue(self.colour.value_ids.filtered(lambda v: v.name == 'ZZ Red'))
        self.assertEqual(
            len(self.size.value_ids.filtered(lambda v: v.name in ('ZZ M', 'ZZ L'))), 2
        )

    def test_compose_reuse_existing_set(self):
        # First build creates a reusable set.
        first = self.composer.composer_create({
            'bundle_name': 'CCBC First',
            'bundle_price': 300,
            'sets': [{
                'mode': 'new', 'set_name': 'CCBC Reusable M', 'set_price': 300, 'quantity': 1,
                'components': [
                    self._component(self.kurti, self.blue, self.m, 4),
                    self._component(self.bottom, self.blue, self.m, 4),
                    self._component(self.dupatta, self.blue, self.m, 4),
                ],
            }],
        })
        reusable_set = self.env['product.template'].browse(
            first['res_id']
        ).cc_textile_bundle_id.member_set_ids
        self.assertEqual(len(reusable_set), 1)

        # Second build references that existing set instead of recreating it.
        second = self.composer.composer_create({
            'bundle_name': 'CCBC Second',
            'bundle_price': 600,
            'sets': [{
                'mode': 'existing',
                'existing_set_id': reusable_set.id,
                'quantity': 2,
            }],
        })
        second_bundle = self.env['product.template'].browse(
            second['res_id']
        ).cc_textile_bundle_id
        self.assertEqual(second_bundle.member_set_ids, reusable_set)
        self.assertEqual(second_bundle.bom_id.bom_line_ids.product_qty, 2)

    def test_delivery_summary_groups_nested_bundle_once(self):
        # A bundle of two sets explodes into six garment moves spread over the
        # two set BoMs; the delivery summary must still show ONE bundle row
        # with the sold quantity, not one row per nested set BoM.
        action = self.composer.composer_create({
            'bundle_name': 'CCBC Summary Bundle',
            'bundle_price': 9000,
            'sets': [
                {
                    'mode': 'new', 'set_name': 'CCBC Summary M', 'set_price': 2800, 'quantity': 1,
                    'components': [
                        self._component(self.kurti, self.red, self.m, 50),
                        self._component(self.bottom, self.red, self.m, 50),
                        self._component(self.dupatta, self.red, self.m, 50),
                    ],
                },
                {
                    'mode': 'new', 'set_name': 'CCBC Summary L', 'set_price': 2800, 'quantity': 1,
                    'components': [
                        self._component(self.kurti, self.blue, self.l, 50),
                        self._component(self.bottom, self.blue, self.l, 50),
                        self._component(self.dupatta, self.blue, self.m, 50),
                    ],
                },
            ],
        })
        bundle_product = self.env['product.template'].browse(
            action['res_id']
        ).product_variant_id

        order = self.env['sale.order'].create({
            'partner_id': self.env['res.partner'].create({'name': 'CCBC Summary Customer'}).id,
            'order_line': [Command.create({
                'product_id': bundle_product.id,
                'product_uom_qty': 10.0,
            })],
        })
        order.action_confirm()
        picking = order.picking_ids
        self.assertEqual(len(picking), 1)
        moves = picking.move_ids.filtered(lambda move: move.state != 'cancel')
        self.assertEqual(len(moves), 6)
        self.assertEqual(len(moves.bom_line_id.bom_id), 2)

        self.assertTrue(picking.cc_textile_has_delivery_summary)
        kit_rows = [
            row for row in picking.cc_textile_delivery_summary_data['rows']
            if row['type'] == 'kit'
        ]
        self.assertEqual(len(kit_rows), 1)
        self.assertEqual(kit_rows[0]['product_id'], bundle_product.id)
        self.assertEqual(kit_rows[0]['demand_qty'], 10.0)
        self.assertEqual(kit_rows[0]['component_label'], '6 items')
