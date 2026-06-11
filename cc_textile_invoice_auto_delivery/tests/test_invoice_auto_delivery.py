from odoo.fields import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_invoice_auto_delivery")
class TestInvoiceAutoDelivery(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Auto Delivery Customer"})
        cls.warehouse = cls.env.user._get_default_warehouse_id()

    @classmethod
    def _create_product(cls, name, qty=0.0, price=100.0):
        product = cls.env["product.product"].create({
            "name": name,
            "sale_ok": True,
            "is_storable": True,
            "invoice_policy": "order",
            "lst_price": price,
            "taxes_id": [Command.clear()],
        })
        if qty:
            cls.env["stock.quant"]._update_available_quantity(
                product,
                cls.warehouse.lot_stock_id,
                qty,
            )
        return product

    def _create_order(self, product, qty=2.0):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": qty,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        return order

    def test_posting_invoice_validates_delivery(self):
        product = self._create_product("Auto Delivered", qty=10.0)
        order = self._create_order(product, qty=2.0)
        picking = order.picking_ids
        self.assertEqual(picking.state, "assigned")

        invoice = order._create_invoices()
        invoice.action_post()

        self.assertEqual(invoice.state, "posted")
        self.assertEqual(picking.state, "done")
        move = picking.move_ids
        self.assertEqual(move.quantity, 2.0)
        self.assertEqual(order.order_line.qty_delivered, 2.0)

    def test_posting_invoice_with_insufficient_stock_forces_delivery(self):
        product = self._create_product("Auto Delivered Short", qty=1.0)
        order = self._create_order(product, qty=5.0)
        picking = order.picking_ids

        invoice = order._create_invoices()
        invoice.action_post()

        self.assertEqual(invoice.state, "posted")
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.move_ids.quantity, 5.0)
        # Documented policy: stock goes negative on over-delivery.
        self.assertLess(
            product.with_context(warehouse_id=self.warehouse.id).qty_available, 0.0
        )

    def test_second_invoice_posts_without_error_when_already_delivered(self):
        product = self._create_product("Auto Delivered Twice", qty=10.0)
        order = self._create_order(product, qty=4.0)
        invoice = order._create_invoices()
        invoice.action_post()
        self.assertEqual(order.picking_ids.state, "done")

        order.order_line.product_uom_qty = 6.0
        second_invoice = order._create_invoices()
        second_invoice.action_post()
        self.assertEqual(second_invoice.state, "posted")

    def test_credit_note_does_not_touch_deliveries(self):
        product = self._create_product("Auto Delivered Refund", qty=10.0)
        order = self._create_order(product, qty=2.0)
        invoice = order._create_invoices()
        invoice.action_post()

        reversal_wizard = self.env["account.move.reversal"].with_context(
            active_model="account.move",
            active_ids=invoice.ids,
        ).create({"journal_id": invoice.journal_id.id})
        reversal = reversal_wizard.refund_moves()
        credit_note = self.env["account.move"].browse(reversal["res_id"])
        credit_note.action_post()

        self.assertEqual(credit_note.state, "posted")
        # The (returnless) order delivery is untouched and stays done.
        self.assertEqual(order.picking_ids.mapped("state"), ["done"])

    def test_invoice_without_sale_order_posts_normally(self):
        product = self._create_product("Plain Invoice Product")
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.partner.id,
            "invoice_line_ids": [Command.create({
                "product_id": product.id,
                "quantity": 1.0,
                "price_unit": 100.0,
                "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()
        self.assertEqual(invoice.state, "posted")
