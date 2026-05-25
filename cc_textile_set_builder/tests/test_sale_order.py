from odoo.fields import Command
from odoo.tests import tagged, TransactionCase

from odoo.addons.website_sale_stock.tests.common import WebsiteSaleStockCommon


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileSetSaleOrder(WebsiteSaleStockCommon, TransactionCase):

    def _create_textile_set_delivery(self, quantity=2):
        component_a = self._create_product(name='101 Kurti', is_storable=True)
        component_b = self._create_product(name='101 Dupatta', is_storable=True)
        normal_product = self._create_product(name='Loose Product', is_storable=True)
        self._add_product_qty_to_wh(component_a.id, 10, self.warehouse.lot_stock_id.id)
        self._add_product_qty_to_wh(component_b.id, 10, self.warehouse.lot_stock_id.id)
        self._add_product_qty_to_wh(normal_product.id, 10, self.warehouse.lot_stock_id.id)

        option_product = self._create_product(name='101 Design Set (Red, M)', is_storable=True)
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': option_product.product_tmpl_id.id,
            'product_id': option_product.id,
            'product_qty': 1.0,
            'type': 'phantom',
            'bom_line_ids': [
                Command.create({'product_id': component_a.id, 'product_qty': 1.0}),
                Command.create({'product_id': component_b.id, 'product_qty': 2.0}),
            ],
        })

        textile_set = self.env['cc.textile.set'].create({
            'name': 'Design 101',
            'code': 'TEST-SET-DELIVERY',
        })
        combo = self.env['product.combo'].create({
            'name': 'Set Options',
            'combo_item_ids': [Command.create({'product_id': option_product.id})],
        })
        combo_product = self._create_product(
            name='101 Design Set',
            type='combo',
            combo_ids=[Command.link(combo.id)],
            cc_textile_set_id=textile_set.id,
        )
        textile_set.write({
            'product_tmpl_id': combo_product.product_tmpl_id.id,
            'combo_id': combo.id,
        })
        option = self.env['cc.textile.set.option'].create({
            'set_id': textile_set.id,
            'name': option_product.display_name,
            'product_tmpl_id': option_product.product_tmpl_id.id,
            'product_id': option_product.id,
            'combo_item_id': combo.combo_item_ids.id,
            'bom_id': bom.id,
        })
        option_product.product_tmpl_id.cc_textile_set_option_id = option

        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'website_id': self.website.id,
        })
        combo_line = self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': combo_product.id,
            'product_uom_qty': quantity,
        })
        self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': option_product.id,
            'product_uom_qty': quantity,
            'linked_line_id': combo_line.id,
            'combo_item_id': combo.combo_item_ids.id,
        })
        self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': normal_product.id,
            'product_uom_qty': 1,
        })
        order.action_confirm()
        picking = order.picking_ids
        picking.action_assign()
        return picking

    def _create_textile_bundle_delivery(self, quantity=2):
        component_a = self._create_product(name='Bundle Kurti', is_storable=True)
        component_b = self._create_product(name='Bundle Bottom', is_storable=True)
        self._add_product_qty_to_wh(component_a.id, 10, self.warehouse.lot_stock_id.id)
        self._add_product_qty_to_wh(component_b.id, 10, self.warehouse.lot_stock_id.id)

        bundle = self.env['cc.textile.bundle'].create({
            'name': 'Bundle 101',
            'code': 'TEST-BUNDLE-DELIVERY',
            'line_ids': [
                Command.create({'product_id': component_a.id, 'quantity': 1.0}),
                Command.create({'product_id': component_b.id, 'quantity': 1.0}),
            ],
        })
        bundle_product = self._create_product(
            name='Bundle 101 Product',
            is_storable=True,
            cc_textile_bundle_id=bundle.id,
        )
        bom = self.env['mrp.bom'].create({
            'product_tmpl_id': bundle_product.product_tmpl_id.id,
            'product_id': bundle_product.id,
            'product_qty': 1.0,
            'type': 'phantom',
            'bom_line_ids': [
                Command.create({'product_id': component_a.id, 'product_qty': 1.0}),
                Command.create({'product_id': component_b.id, 'product_qty': 1.0}),
            ],
        })
        bundle.write({
            'product_tmpl_id': bundle_product.product_tmpl_id.id,
            'product_id': bundle_product.id,
            'bom_id': bom.id,
        })

        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'website_id': self.website.id,
        })
        self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': bundle_product.id,
            'product_uom_qty': quantity,
        })
        order.action_confirm()
        picking = order.picking_ids
        picking.action_assign()
        return picking

    def _create_normal_delivery(self):
        product = self._create_product(name='Normal Product', is_storable=True)
        self._add_product_qty_to_wh(product.id, 10, self.warehouse.lot_stock_id.id)
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'website_id': self.website.id,
        })
        self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': product.id,
            'product_uom_qty': 1,
        })
        order.action_confirm()
        picking = order.picking_ids
        picking.action_assign()
        return picking

    def _create_textile_set_sale_order(self, quantity=2):
        textile_set = self.env['cc.textile.set'].create({
            'name': 'Manual Price Design',
            'code': 'TEST-SET-MANUAL-PRICE',
        })
        option_product = self._create_product(
            name='Manual Price Set Option',
            invoice_policy='order',
            list_price=40.0,
        )
        combo = self.env['product.combo'].create({
            'name': 'Manual Price Set Options',
            'combo_item_ids': [Command.create({'product_id': option_product.id})],
        })
        combo_product = self._create_product(
            name='Manual Price Design Set',
            type='combo',
            list_price=40.0,
            combo_ids=[Command.link(combo.id)],
            cc_textile_set_id=textile_set.id,
        )
        textile_set.write({
            'product_tmpl_id': combo_product.product_tmpl_id.id,
            'combo_id': combo.id,
        })
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'website_id': self.website.id,
        })
        combo_line = self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': combo_product.id,
            'product_uom_qty': quantity,
        })
        option_line = self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': option_product.id,
            'product_uom_qty': quantity,
            'linked_line_id': combo_line.id,
            'combo_item_id': combo.combo_item_ids.id,
        })
        return order, combo_line, option_line

    def test_textile_set_cart_update_returns_max_saleable_warning(self):
        option_product = self._create_product(
            name='Set Option Product',
            is_storable=True,
            allow_out_of_stock_order=False,
        )
        self._add_product_qty_to_wh(option_product.id, 4, self.warehouse.lot_stock_id.id)

        textile_set = self.env['cc.textile.set'].create({
            'name': 'Design 101',
            'code': 'TEST-SET-101',
        })
        combo = self.env['product.combo'].create({
            'name': 'Set Options',
            'combo_item_ids': [Command.create({'product_id': option_product.id})],
        })
        combo_product = self._create_product(
            name='Design 101',
            type='combo',
            combo_ids=[Command.link(combo.id)],
            cc_textile_set_id=textile_set.id,
        )
        textile_set.write({
            'product_tmpl_id': combo_product.product_tmpl_id.id,
            'combo_id': combo.id,
        })

        order = self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'website_id': self.website.id,
        })
        combo_line = self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': combo_product.id,
            'product_uom_qty': 4,
        })
        option_line = self.env['sale.order.line'].create({
            'order_id': order.id,
            'product_id': option_product.id,
            'product_uom_qty': 4,
            'linked_line_id': combo_line.id,
            'combo_item_id': combo.combo_item_ids.id,
        })

        values = order._cart_update_line_quantity(combo_line.id, 5)

        self.assertEqual(values['quantity'], 4)
        self.assertEqual(combo_line.product_uom_qty, 4)
        self.assertEqual(option_line.product_uom_qty, 4)
        self.assertEqual(
            values['warning'],
            'Maximum saleable quantity is 4 right now.',
        )

    def test_textile_set_delivery_summary_shows_kit_rows(self):
        picking = self._create_textile_set_delivery()
        summary = picking.cc_textile_delivery_summary_data
        rows = summary['rows']

        self.assertTrue(picking.cc_textile_has_delivery_summary)
        self.assertNotIn('101 Design Set (Red, M)', picking.move_ids.product_id.mapped('display_name'))
        self.assertIn('101 Kurti', picking.move_ids.product_id.mapped('display_name'))
        self.assertIn('101 Design Set (Red, M)', [row['product_name'] for row in rows])
        self.assertIn('Loose Product', [row['product_name'] for row in rows])
        set_row = next(row for row in rows if row['product_name'] == '101 Design Set (Red, M)')
        self.assertEqual(set_row['demand_qty_display'], '2')
        self.assertEqual(set_row['component_label'], '2 items')

    def test_textile_bundle_delivery_summary_shows_bundle_row(self):
        picking = self._create_textile_bundle_delivery()
        summary = picking.cc_textile_delivery_summary_data
        rows = summary['rows']

        self.assertTrue(picking.cc_textile_has_delivery_summary)
        self.assertNotIn('Bundle 101 Product', picking.move_ids.product_id.mapped('display_name'))
        self.assertIn('Bundle Kurti', picking.move_ids.product_id.mapped('display_name'))
        self.assertEqual([row['product_name'] for row in rows], ['Bundle 101 Product'])
        self.assertEqual(rows[0]['demand_qty_display'], '2')
        self.assertEqual(rows[0]['component_label'], '2 items')

    def test_normal_delivery_does_not_prepare_textile_summary(self):
        picking = self._create_normal_delivery()

        self.assertFalse(picking.cc_textile_has_delivery_summary)
        self.assertFalse(picking.cc_textile_delivery_summary_data)

    def test_combo_child_manual_price_is_preserved_on_quantity_change(self):
        order, combo_line, option_line = self._create_textile_set_sale_order()

        option_line.price_unit = 65.0
        combo_line.product_uom_qty = 3
        option_line.product_uom_qty = 3

        self.assertTrue(option_line.cc_textile_editable_combo_item_price)
        self.assertEqual(option_line.price_unit, 65.0)
        self.assertEqual(order.amount_untaxed, 195.0)

    def test_combo_child_manual_price_is_used_on_invoice(self):
        order, _combo_line, option_line = self._create_textile_set_sale_order()

        option_line.price_unit = 65.0
        order.action_confirm()
        invoice = order._create_invoices(final=True)
        invoice_line = invoice.invoice_line_ids.filtered(
            lambda line: line.product_id == option_line.product_id
        )

        self.assertEqual(len(invoice_line), 1)
        self.assertEqual(invoice_line.price_unit, 65.0)
        self.assertEqual(invoice_line.quantity, 2)
        self.assertEqual(invoice.amount_untaxed, 130.0)
