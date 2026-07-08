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

    def test_bundle_sold_set_rows_distribute_to_net_amount(self):
        """A sold bundle expands into one row per set: the set's own price is
        the Rate, and the bundle's net amount is distributed across the sets by
        list value so the amounts sum to it exactly (amount = disc_rate * qty)."""
        set_a = self._create_product(name='Kurti Set', is_storable=True, list_price=400.0)
        set_b = self._create_product(name='Palazzo Set', is_storable=True, list_price=700.0)
        bundle = self.env['cc.textile.bundle'].create({
            'name': 'Diwali Bundle',
            'code': 'TEST-BUNDLE-ROWS',
            'kind': 'bundle',
            'line_ids': [
                Command.create({'product_id': set_a.id, 'quantity': 1.0}),
                Command.create({'product_id': set_b.id, 'quantity': 2.0}),
            ],
        })

        # 3 bundles sold for a net 3000 (list value would be 3*(400+2*700)=5400).
        rows = bundle._cc_textile_sold_set_rows(sold_qty=3, net_amount=3000.0)

        self.assertEqual(len(rows), 2)
        # Rate = each set's own list price.
        self.assertEqual([r['rate'] for r in rows], [400.0, 700.0])
        # Qty = set qty in bundle * bundles sold.
        self.assertEqual([r['quantity'] for r in rows], [3.0, 6.0])
        # Amounts sum to the sold net amount exactly (last row absorbs residual).
        self.assertAlmostEqual(sum(r['amount'] for r in rows), 3000.0, places=2)
        # amount == disc_rate * qty on every row.
        for r in rows:
            self.assertAlmostEqual(r['disc_rate'] * r['quantity'], r['amount'], places=6)
        # Distributed by list value: set A share = 1200 * 3000/5400.
        self.assertAlmostEqual(rows[0]['amount'], 1200.0 * 3000.0 / 5400.0, places=2)

    def test_bundle_sold_set_rows_zero_list_value(self):
        """When every set is free the distribution factor is zero, not a
        ZeroDivisionError, and all amounts are zero."""
        free_set = self._create_product(name='Free Set', is_storable=True, list_price=0.0)
        bundle = self.env['cc.textile.bundle'].create({
            'name': 'Free Bundle',
            'code': 'TEST-BUNDLE-FREE',
            'kind': 'bundle',
            'line_ids': [Command.create({'product_id': free_set.id, 'quantity': 1.0})],
        })

        rows = bundle._cc_textile_sold_set_rows(sold_qty=1, net_amount=0.0)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['amount'], 0.0)
        self.assertEqual(rows[0]['disc_rate'], 0.0)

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

    def test_product_create_assigns_missing_textile_barcode(self):
        product = self._create_product(name='101 Barcode Product', is_storable=True)

        self.assertTrue(product.barcode)
        self.assertTrue(product.barcode.startswith('101'))
        self.assertTrue(product.cc_textile_auto_barcode)

    def test_variant_barcode_uses_name_number_and_attributes(self):
        color = self.env['product.attribute'].create({'name': 'Color'})
        red = self.env['product.attribute.value'].create({'name': 'Red', 'attribute_id': color.id})
        size = self.env['product.attribute'].create({'name': 'Size'})
        medium = self.env['product.attribute.value'].create({'name': 'M', 'attribute_id': size.id})
        template = self.env['product.template'].with_context(skip_cc_textile_auto_barcode=True).create({
            'name': '101 Kurti',
            'is_storable': True,
            'attribute_line_ids': [
                Command.create({'attribute_id': color.id, 'value_ids': [Command.link(red.id)]}),
                Command.create({'attribute_id': size.id, 'value_ids': [Command.link(medium.id)]}),
            ],
        })
        product = template.product_variant_id

        product._cc_textile_assign_missing_barcodes()

        self.assertEqual(product.barcode, '101REDM001')

    def test_existing_barcode_is_preserved(self):
        product = self._create_product(name='Manual Barcode Product', barcode='MANUAL-001')

        product._cc_textile_assign_missing_barcodes()

        self.assertEqual(product.barcode, 'MANUAL-001')

    def test_barcode_wizard_generates_missing_only(self):
        missing_template = self.env['product.template'].with_context(
            skip_cc_textile_auto_barcode=True
        ).create({'name': 'Missing Barcode Product', 'is_storable': True})
        missing_product = missing_template.product_variant_id
        manual_product = self._create_product(name='Manual Wizard Product', barcode='MANUAL-002')

        wizard = self.env['cc.textile.barcode.wizard'].with_context(
            default_product_ids=(missing_product | manual_product).ids
        ).create({})
        wizard.action_save_barcodes()

        self.assertTrue(missing_product.barcode.startswith('MISSINGBARCO'))
        self.assertEqual(manual_product.barcode, 'MANUAL-002')

    def test_barcode_wizard_can_regenerate_old_generated_barcode(self):
        product = self._create_product(name='101 Legacy Product', barcode='TXT0000000001')

        wizard = self.env['cc.textile.barcode.wizard'].with_context(
            default_product_ids=product.ids
        ).create({})
        line = wizard.line_ids
        self.assertEqual(line.status, 'needs_review')
        self.assertEqual(line.new_barcode, '101001')
        wizard.action_save_barcodes()

        self.assertEqual(product.barcode, '101001')
        self.assertTrue(product.cc_textile_auto_barcode)

    def test_barcode_wizard_can_update_selected_existing_barcode(self):
        product = self._create_product(name='101 Existing Barcode Product', barcode='MANUAL-004')

        wizard = self.env['cc.textile.barcode.wizard'].with_context(
            default_product_ids=product.ids
        ).create({})
        line = wizard.line_ids
        self.assertFalse(line.include)
        line.write({
            'include': True,
            'new_barcode': '101EXISTING001',
        })
        wizard.action_save_barcodes()

        self.assertEqual(product.barcode, '101EXISTING001')
        self.assertTrue(product.cc_textile_auto_barcode)

    def test_manual_barcode_write_clears_generated_marker(self):
        product = self._create_product(name='101 Manual Override Product', is_storable=True)
        self.assertTrue(product.cc_textile_auto_barcode)

        product.barcode = 'MANUAL-003'

        self.assertFalse(product.cc_textile_auto_barcode)

    def test_set_barcode_scope_uses_combo_and_option_products(self):
        textile_set = self.env['cc.textile.set'].create({
            'name': 'Barcode Set',
            'code': 'TEST-BARCODE-SET',
        })
        option_product = self._create_product(name='Barcode Set Option')
        combo = self.env['product.combo'].create({
            'name': 'Barcode Set Options',
            'combo_item_ids': [Command.create({'product_id': option_product.id})],
        })
        combo_product = self._create_product(
            name='Barcode Set Product',
            type='combo',
            combo_ids=[Command.link(combo.id)],
            cc_textile_set_id=textile_set.id,
        )
        option = self.env['cc.textile.set.option'].create({
            'set_id': textile_set.id,
            'name': option_product.display_name,
            'product_tmpl_id': option_product.product_tmpl_id.id,
            'product_id': option_product.id,
            'combo_item_id': combo.combo_item_ids.id,
        })
        option_product.product_tmpl_id.cc_textile_set_option_id = option
        textile_set.write({
            'product_tmpl_id': combo_product.product_tmpl_id.id,
            'combo_id': combo.id,
        })

        self.assertEqual(
            set(textile_set._cc_textile_barcode_products().ids),
            set((combo_product | option_product).ids),
        )

    def test_set_option_barcode_uses_set_prefix_and_option_attributes(self):
        color = self.env['product.attribute'].create({'name': 'Color'})
        red = self.env['product.attribute.value'].create({'name': 'Red', 'attribute_id': color.id})
        size = self.env['product.attribute'].create({'name': 'Size'})
        medium = self.env['product.attribute.value'].create({'name': 'M', 'attribute_id': size.id})
        textile_set = self.env['cc.textile.set'].create({
            'name': '101 Design Set',
            'code': 'TEST-BARCODE-SET-OPTION',
            'matching_attribute_ids': [Command.set((color | size).ids)],
        })
        kit_template = self.env['product.template'].with_context(skip_cc_textile_auto_barcode=True).create({
            'name': '101 Design Set - Red / M',
            'is_storable': True,
        })
        option = self.env['cc.textile.set.option'].create({
            'set_id': textile_set.id,
            'name': 'Red / M',
            'option_key': '{"%s": %s, "%s": %s}' % (color.id, red.id, size.id, medium.id),
            'product_tmpl_id': kit_template.id,
            'product_id': kit_template.product_variant_id.id,
        })
        kit_template.cc_textile_set_option_id = option

        option.product_id._cc_textile_assign_missing_barcodes()

        self.assertEqual(option.product_id.barcode, 'SET101REDM001')

    def test_bundle_barcode_scope_uses_bundle_product(self):
        component = self._create_product(name='Bundle Component')
        bundle_product = self._create_product(name='Barcode Bundle Product', is_storable=True)
        bundle = self.env['cc.textile.bundle'].create({
            'name': 'Barcode Bundle',
            'code': 'TEST-BARCODE-BUNDLE',
            'product_tmpl_id': bundle_product.product_tmpl_id.id,
            'product_id': bundle_product.id,
            'line_ids': [Command.create({'product_id': component.id, 'quantity': 1.0})],
        })

        self.assertEqual(bundle._cc_textile_barcode_products(), bundle_product)

    def test_bundle_barcode_uses_bundle_prefix(self):
        bundle_product = self.env['product.template'].with_context(skip_cc_textile_auto_barcode=True).create({
            'name': '101 Festival Bundle',
            'is_storable': True,
            'cc_textile_bundle_id': self.env['cc.textile.bundle'].create({
                'name': '101 Festival Bundle',
                'code': 'TEST-BUNDLE-BARCODE',
            }).id,
        }).product_variant_id

        bundle_product._cc_textile_assign_missing_barcodes()

        self.assertEqual(bundle_product.barcode, 'BND101001')
