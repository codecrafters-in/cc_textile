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

    @staticmethod
    def _post_with_lr_no(invoice, lr_no="LR-TEST-001"):
        invoice.cc_textile_lr_no = lr_no
        invoice.action_post()

    def test_posting_invoice_validates_delivery(self):
        product = self._create_product("Auto Delivered", qty=10.0)
        order = self._create_order(product, qty=2.0)
        picking = order.picking_ids
        self.assertEqual(picking.state, "assigned")

        invoice = order._create_invoices()
        self._post_with_lr_no(invoice)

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
        self._post_with_lr_no(invoice)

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
        self._post_with_lr_no(invoice)
        self.assertEqual(order.picking_ids.state, "done")

        # Increasing the ordered qty creates a new delivery for the extra units;
        # the already-done picking is left untouched and only the new one is
        # validated when the second invoice (with its own LR No) is posted.
        order.order_line.product_uom_qty = 6.0
        new_picking = order.picking_ids.filtered(lambda picking: picking.state != "done")
        self.assertTrue(new_picking)
        second_invoice = order._create_invoices()
        self._post_with_lr_no(second_invoice, "LR-TEST-002")
        self.assertEqual(second_invoice.state, "posted")
        self.assertEqual(set(order.picking_ids.mapped("state")), {"done"})

    def test_credit_note_does_not_touch_deliveries(self):
        product = self._create_product("Auto Delivered Refund", qty=10.0)
        order = self._create_order(product, qty=2.0)
        invoice = order._create_invoices()
        self._post_with_lr_no(invoice)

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

    def test_posting_allowed_without_lr_no_flags_lr_missing(self):
        product = self._create_product("LR Optional", qty=10.0)
        order = self._create_order(product, qty=2.0)
        invoice = order._create_invoices()
        self.assertFalse(invoice.cc_textile_lr_missing, "draft invoices are not flagged")

        invoice.action_post()

        self.assertEqual(invoice.state, "posted")
        self.assertEqual(order.picking_ids.state, "done")
        self.assertTrue(invoice.cc_textile_lr_missing)
        self.assertEqual(invoice.cc_textile_lr_display, "LR Missing")
        self.assertIn(invoice, self.env["account.move"].search([("cc_textile_lr_missing", "=", True)]))

        # adding the LR No later clears the flag
        invoice.cc_textile_lr_no = "LR-LATE-1"
        self.assertFalse(invoice.cc_textile_lr_missing)
        self.assertEqual(invoice.cc_textile_lr_display, "LR-LATE-1")

    def test_delivery_details_saved_on_invoice(self):
        product = self._create_product("LR Detailed", qty=10.0)
        order = self._create_order(product, qty=2.0)
        invoice = order._create_invoices()
        invoice.write({
            "cc_textile_transport_partner_name": "VRL Logistics",
            "cc_textile_lr_no": "LR-2026-0451",
            "cc_textile_package_count": 12,
            "cc_textile_total_set": 48,
        })

        invoice.action_post()

        self.assertEqual(invoice.state, "posted")
        self.assertEqual(order.picking_ids.state, "done")
        self.assertEqual(invoice.cc_textile_transport_partner_name, "VRL Logistics")
        self.assertEqual(invoice.cc_textile_lr_no, "LR-2026-0451")
        self.assertEqual(invoice.cc_textile_package_count, 12)
        self.assertEqual(invoice.cc_textile_total_set, 48)

    def test_lr_no_not_required_without_pending_delivery(self):
        # SO-less invoice: no delivery, no LR No required.
        product = self._create_product("Plain Invoice No LR")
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
