from odoo.fields import Command
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_website_transport_partner")
class TestTransportInvoiceFlow(TransactionCase):
    """Transport partner name flow: partner -> sale order -> invoice, and the
    write-back from invoice/order edits to the customer's saved default."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Transport Flow Customer"})
        cls.warehouse = cls.env.user._get_default_warehouse_id()
        cls.product = cls.env["product.product"].create({
            "name": "Transport Flow Product",
            "sale_ok": True,
            "is_storable": True,
            "invoice_policy": "order",
            "lst_price": 100.0,
            "taxes_id": [Command.clear()],
        })
        cls.env["stock.quant"]._update_available_quantity(
            cls.product, cls.warehouse.lot_stock_id, 100.0,
        )

    def _create_order(self, transport_name=False):
        vals = {
            "partner_id": self.partner.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 2.0,
                "tax_ids": [Command.clear()],
            })],
        }
        if transport_name:
            vals["cc_textile_transport_partner_name"] = transport_name
        order = self.env["sale.order"].create(vals)
        order.action_confirm()
        return order

    def _create_transport_contact(self, name="Tablet Trans Co"):
        if "cc_textile_transport_id" not in self.env["sale.order"]._fields:
            self.skipTest("cc_textile_tablet_sales is not installed")
        return self.env["res.partner"].create({"name": name, "is_transport": True})

    def test_invoice_gets_typed_name_from_order(self):
        order = self._create_order(transport_name="VRL Logistics")
        invoice = order._create_invoices()
        self.assertEqual(invoice.cc_textile_transport_partner_name, "VRL Logistics")

    def test_invoice_falls_back_to_tablet_contact(self):
        contact = self._create_transport_contact()
        order = self._create_order()
        order.cc_textile_transport_id = contact
        # Picking the contact fills the typed name on the order.
        self.assertEqual(order.cc_textile_transport_partner_name, "Tablet Trans Co")
        # Pre-existing tablet orders have the contact but no typed name: the
        # invoice still gets the contact's name through the fallback.
        order.cc_textile_transport_partner_name = False
        invoice = order._create_invoices()
        self.assertEqual(invoice.cc_textile_transport_partner_name, "Tablet Trans Co")

    def test_tablet_contact_keeps_existing_typed_name(self):
        contact = self._create_transport_contact()
        order = self._create_order(transport_name="Typed Trans")
        order.cc_textile_transport_id = contact
        self.assertEqual(order.cc_textile_transport_partner_name, "Typed Trans")

    def test_tablet_contact_write_updates_partner_default(self):
        contact = self._create_transport_contact()
        order = self._create_order()
        order.cc_textile_transport_id = contact
        self.assertEqual(
            self.partner.commercial_partner_id.cc_textile_transport_partner_name,
            "Tablet Trans Co",
        )

    def test_invoice_edit_syncs_order_and_partner_default(self):
        order = self._create_order(transport_name="VRL Logistics")
        invoice = order._create_invoices()
        invoice.cc_textile_transport_partner_name = "Blue Dart"
        self.assertEqual(order.cc_textile_transport_partner_name, "Blue Dart")
        self.assertEqual(
            self.partner.commercial_partner_id.cc_textile_transport_partner_name,
            "Blue Dart",
        )

    def test_blank_invoice_name_blanks_order_keeps_partner_default(self):
        self.partner.cc_textile_transport_partner_name = "Saved Trans"
        order = self._create_order(transport_name="VRL Logistics")
        invoice = order._create_invoices()
        invoice.cc_textile_transport_partner_name = False
        self.assertFalse(order.cc_textile_transport_partner_name)
        self.assertEqual(self.partner.cc_textile_transport_partner_name, "Saved Trans")

    def test_order_edit_updates_partner_default(self):
        order = self._create_order()
        order.cc_textile_transport_partner_name = "Gati Transport"
        self.assertEqual(
            self.partner.cc_textile_transport_partner_name, "Gati Transport",
        )
        # Blanking the order keeps the previously saved default.
        order.cc_textile_transport_partner_name = False
        self.assertEqual(
            self.partner.cc_textile_transport_partner_name, "Gati Transport",
        )

    def test_onchange_partner_prefills_saved_default(self):
        self.partner.cc_textile_transport_partner_name = "Saved Trans"
        form = Form(self.env["sale.order"])
        form.partner_id = self.partner
        self.assertEqual(form.cc_textile_transport_partner_name, "Saved Trans")

    def test_grouped_invoice_takes_first_non_empty_name(self):
        order_a = self._create_order()
        order_b = self._create_order(transport_name="B Trans")
        invoices = (order_a + order_b)._create_invoices()
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices.cc_textile_transport_partner_name, "B Trans")
        # Backfilling the merged invoice at creation must not fan out to the
        # other order or the customer's saved default.
        self.assertFalse(order_a.cc_textile_transport_partner_name)
        self.assertFalse(self.partner.cc_textile_transport_partner_name)
