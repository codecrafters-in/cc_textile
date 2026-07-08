from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileLabelQuantity(TransactionCase):
    """Cascade default 'Print Qty' for the barcode label wizard.

    Reproduces the worked example: 10 red kurti / 15 black kurti / 12 red
    bottom / 18 black bottom, sets of 1 kurti + 1 bottom, and a bundle of one
    red set + one black set. Selecting all of them together must allocate the
    shared piece stock top-down (bundle first) so nothing is double-counted.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stock_location = cls.env.ref('stock.stock_location_stock')
        cls.Wizard = cls.env['cc.textile.barcode.wizard']
        Bundle = cls.env['cc.textile.bundle']

        # Loose garment pieces with the example's on-hand quantities.
        cls.kurti_red = cls._piece('CCLQ Kurti Red', 10)
        cls.kurti_black = cls._piece('CCLQ Kurti Black', 15)
        cls.bottom_red = cls._piece('CCLQ Bottom Red', 12)
        cls.bottom_black = cls._piece('CCLQ Bottom Black', 18)

        # Sets: 1 kurti + 1 bottom of each colour.
        cls.set_red = Bundle._cc_textile_create_kit(
            name='CCLQ Set Red', price=0.0, kind='set',
            lines=[{'product_id': cls.kurti_red.id, 'quantity': 1},
                   {'product_id': cls.bottom_red.id, 'quantity': 1}])
        cls.set_black = Bundle._cc_textile_create_kit(
            name='CCLQ Set Black', price=0.0, kind='set',
            lines=[{'product_id': cls.kurti_black.id, 'quantity': 1},
                   {'product_id': cls.bottom_black.id, 'quantity': 1}])
        # Bundle: 1 red set + 1 black set.
        cls.bundle = Bundle._cc_textile_create_kit(
            name='CCLQ Bundle', price=0.0, kind='bundle',
            lines=[{'product_id': cls.set_red.product_id.id, 'quantity': 1},
                   {'product_id': cls.set_black.product_id.id, 'quantity': 1}])

    @classmethod
    def _piece(cls, name, on_hand):
        product = cls.env['product.product'].create({
            'name': name,
            'type': 'consu',
            'is_storable': True,
        })
        cls.env['stock.quant']._update_available_quantity(product, cls.stock_location, on_hand)
        return product

    def test_cascade_default_quantities(self):
        products = (
            self.bundle.product_id | self.set_red.product_id | self.set_black.product_id
            | self.kurti_red | self.kurti_black | self.bottom_red | self.bottom_black
        )
        quantities = self.Wizard._cc_textile_default_label_quantities(products)
        self.assertEqual(quantities[self.bundle.product_id.id], 10)
        self.assertEqual(quantities[self.set_red.product_id.id], 0)
        self.assertEqual(quantities[self.set_black.product_id.id], 5)
        self.assertEqual(quantities[self.kurti_red.id], 0)
        self.assertEqual(quantities[self.kurti_black.id], 0)
        self.assertEqual(quantities[self.bottom_red.id], 2)
        self.assertEqual(quantities[self.bottom_black.id], 3)

    def test_kit_alone_equals_buildable(self):
        quantities = self.Wizard._cc_textile_default_label_quantities(self.bundle.product_id)
        self.assertEqual(quantities[self.bundle.product_id.id], 10)
        # Independent buildable is also what MRP surfaces on the kit product.
        self.assertEqual(self.bundle.product_id.qty_available, 10)

    def test_loose_piece_defaults_to_on_hand(self):
        quantities = self.Wizard._cc_textile_default_label_quantities(self.bottom_red)
        self.assertEqual(quantities[self.bottom_red.id], 12)

    def test_set_alone_ignores_bundle(self):
        products = self.set_red.product_id | self.set_black.product_id
        quantities = self.Wizard._cc_textile_default_label_quantities(products)
        # With no bundle competing, each set builds from its own pieces.
        self.assertEqual(quantities[self.set_red.product_id.id], 10)   # min(10, 12)
        self.assertEqual(quantities[self.set_black.product_id.id], 15)  # min(15, 18)
