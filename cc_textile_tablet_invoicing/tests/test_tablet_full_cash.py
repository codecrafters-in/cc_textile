import base64

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

# Minimal single-page PDF, enough for the attachment pipeline.
TINY_PDF = base64.b64encode(
    b"%PDF-1.1\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 10 10]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF"
).decode()


@tagged("post_install", "-at_install", "cc_textile_tablet_invoicing")
class TestTabletFullCash(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.ref("cc_textile_small_bills.group_small_bills_enabled").write({
            "user_ids": [Command.link(cls.env.user.id)],
        })
        cls.env.registry.clear_cache("groups")
        cls.partner = cls.env["res.partner"].create({"name": "Tablet Cash Customer"})
        cls.product = cls.env["product.product"].create({
            "name": "Tablet Cash Product",
            "sale_ok": True,
            "is_storable": True,
            "invoice_policy": "order",
            "lst_price": 250.0,
            "taxes_id": [Command.clear()],
        })
        warehouse = cls.env.user._get_default_warehouse_id()
        cls.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": cls.product.id,
            "inventory_quantity": 20.0,
            "location_id": warehouse.lot_stock_id.id,
        }).action_apply_inventory()

    def _create_full_cash_order(self, qty=4.0):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "cc_textile_full_cash": True,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": qty,
                "price_unit": 250.0,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        return order

    def test_tablet_create_invoice_issues_cash_bill(self):
        order = self._create_full_cash_order()
        self.assertEqual(order.cc_textile_tablet_pay_stage, "to_invoice")

        payload = self.env["sale.order"].cc_textile_tablet_create_invoice(
            order.id,
            lr_no="LR-TAB-1",
            package_count=3,
            total_set=8,
            attachments=[{"name": "lr-receipt.pdf", "data": TINY_PDF}],
        )
        self.assertTrue(payload["full_cash"])
        # No accounting document; a standalone cash bill instead.
        self.assertFalse(order.invoice_ids)
        cash_invoice = order._cc_textile_standalone_small_invoices()
        self.assertEqual(len(cash_invoice), 1)
        self.assertEqual(cash_invoice.total_amount, 1000.0)
        self.assertEqual(cash_invoice.cc_textile_lr_no, "LR-TAB-1")
        self.assertEqual(cash_invoice.cc_textile_package_count, 3)
        self.assertEqual(cash_invoice.cc_textile_total_set, 8)
        # Dispatch document landed on the cash bill.
        self.assertEqual(len(cash_invoice.cc_textile_whatsapp_attachment_ids), 1)
        # Delivery was validated by the cash bill.
        self.assertEqual(order.picking_ids.mapped("state"), ["done"])
        self.assertEqual(order.cc_textile_tablet_pay_stage, "unpaid")
        self.assertFalse(payload["invoice"])
        self.assertEqual(len(payload["small_invoices"]), 1)

    def test_tablet_create_invoice_requires_lr_for_cash_bill(self):
        order = self._create_full_cash_order()
        with self.assertRaises(UserError):
            self.env["sale.order"].cc_textile_tablet_create_invoice(order.id)

    def test_tablet_payment_routes_to_cash_bill(self):
        order = self._create_full_cash_order()
        self.env["sale.order"].cc_textile_tablet_create_invoice(order.id, lr_no="LR-TAB-2")
        cash_invoice = order._cc_textile_standalone_small_invoices()

        self.env["sale.order"].cc_textile_tablet_register_payment(order.id, amount=400.0)
        self.assertEqual(cash_invoice.paid_amount, 400.0)
        self.assertEqual(order.cc_textile_tablet_pay_stage, "partial")

        # No amount -> settles the remaining balance.
        self.env["sale.order"].cc_textile_tablet_register_payment(order.id)
        self.assertEqual(cash_invoice.payment_state, "paid")
        self.assertEqual(order.cc_textile_tablet_pay_stage, "paid")
        # Still no accounting entries anywhere.
        self.assertFalse(order.invoice_ids)
        self.assertFalse(self.env["account.payment"].search([("partner_id", "=", self.partner.id)]))

    def test_tablet_cancel_invoice_cancels_cash_bill(self):
        order = self._create_full_cash_order()
        self.env["sale.order"].cc_textile_tablet_create_invoice(order.id, lr_no="LR-TAB-3")
        payload = self.env["sale.order"].cc_textile_tablet_cancel_invoice(order.id)
        self.assertTrue(payload["full_cash"])
        self.assertFalse(order._cc_textile_standalone_small_invoices())
        self.assertEqual(order.cc_textile_tablet_pay_stage, "to_invoice")

    def test_tablet_split_editor_blocked_on_full_cash(self):
        order = self._create_full_cash_order()
        with self.assertRaises(UserError):
            self.env["sale.order"].cc_textile_tablet_set_small_bill_discount(order.id, 50.0)
        with self.assertRaises(UserError):
            self.env["sale.order"].cc_textile_tablet_create_small_bill(
                order.id, [{"line_id": order.order_line.id, "small_bill_amount": 100.0}],
            )
        payload = order._cc_textile_tablet_payload()
        self.assertFalse(payload["can_set_small_bill"])
