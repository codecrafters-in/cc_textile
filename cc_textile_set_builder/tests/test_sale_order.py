from odoo.fields import Command
from odoo.tests import tagged, TransactionCase

from odoo.addons.website_sale_stock.tests.common import WebsiteSaleStockCommon


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileSetSaleOrder(WebsiteSaleStockCommon, TransactionCase):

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
