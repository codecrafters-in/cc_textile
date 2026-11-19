from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.cc_textile_set_builder.models.cc_textile_bundle import (
    cc_textile_extract_design_no,
)


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestBundleDesignFields(TransactionCase):

    def test_extract_design_no(self):
        self.assertEqual(cc_textile_extract_design_no("Design 101 — S, M — Red"), "101")
        self.assertEqual(cc_textile_extract_design_no("Set 101 M Red"), "101")
        self.assertEqual(cc_textile_extract_design_no("Design V-1533"), "V-1533")
        self.assertEqual(cc_textile_extract_design_no("Cotton Saree"), "")

    def _make_set(self, name, price=200.0):
        product = self.env['product.product'].create({
            'name': name, 'type': 'consu', 'is_storable': True, 'list_price': 50.0,
        })
        return self.env['cc.textile.bundle']._cc_textile_create_kit(
            name, price, [{'product_id': product.id, 'quantity': 1.0}],
            kind='set', assign_barcode=False,
        )

    def _make_bundle(self, name='Design 777 Bundle', price=1000.0, qty=5.0):
        set_kit = self._make_set('Design 777 Set')
        return self.env['cc.textile.bundle']._cc_textile_create_kit(
            name, price, [{'product_id': set_kit.product_id.id, 'quantity': qty}],
            assign_barcode=False,
        )

    def test_price_per_set(self):
        bundle = self._make_bundle()
        self.assertEqual(bundle.design_no, '777')
        self.assertAlmostEqual(bundle.price_per_set, 200.0)
        bundle.list_price = 500.0
        self.assertAlmostEqual(bundle.price_per_set, 100.0)
        bundle.line_ids.quantity = 10.0
        self.assertAlmostEqual(bundle.price_per_set, 50.0)

    def test_copy_raises(self):
        bundle = self._make_bundle()
        with self.assertRaises(UserError):
            bundle.copy()

    def test_create_without_code(self):
        bundle = self.env['cc.textile.bundle'].create({'name': 'No Code Kit'})
        self.assertTrue(bundle.code)

    def test_duplicate_in_composer(self):
        bundle = self._make_bundle()
        action = bundle.action_duplicate_in_composer()
        self.assertEqual(action['tag'], 'cc_textile_bundle_composer')
        self.assertEqual(action['context'], {'cc_bc_copy_from': bundle.id})
        with self.assertRaises(UserError):
            self._make_set('Plain Set').action_duplicate_in_composer()
