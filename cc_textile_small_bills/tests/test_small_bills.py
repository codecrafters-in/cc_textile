from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from lxml import etree


@tagged("post_install", "-at_install", "cc_textile_small_bills")
class TestSmallBills(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("cc_textile_small_bills.enabled", "1")
        cls.partner = cls.env["res.partner"].create({"name": "Small Bills Customer"})
        cls.sales_user = new_test_user(
            cls.env,
            login="cc_small_bill_sales_user",
            groups="sales_team.group_sale_salesman",
            name="Small Bill Sales User",
        )
        cls.manager = new_test_user(
            cls.env,
            login="cc_small_bill_manager",
            groups="sales_team.group_sale_manager",
            name="Small Bill Manager",
        )
        cls.product = cls.env["product.product"].create({
            "name": "Small Bill Product",
            "sale_ok": True,
            "is_storable": True,
            "invoice_policy": "order",
            "lst_price": 300.0,
            "taxes_id": [Command.clear()],
        })
        warehouse = cls.env.user._get_default_warehouse_id()
        cls.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": cls.product.id,
            "inventory_quantity": 10.0,
            "location_id": warehouse.lot_stock_id.id,
        }).action_apply_inventory()

    def _create_order(self, qty=2.0, price=300.0):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "partner_invoice_id": self.partner.id,
            "partner_shipping_id": self.partner.id,
            "user_id": self.sales_user.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": qty,
                "price_unit": price,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        return order

    def _create_service_delivery_order(self):
        product = self.env["product.product"].create({
            "name": "Small Bill Service Delivery",
            "sale_ok": True,
            "type": "service",
            "invoice_policy": "delivery",
            "lst_price": 300.0,
            "taxes_id": [Command.clear()],
        })
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "partner_invoice_id": self.partner.id,
            "partner_shipping_id": self.partner.id,
            "user_id": self.sales_user.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": 2.0,
                "price_unit": 300.0,
                "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        return order, product

    def _create_small_bill(self, order, billed_amount=360.0):
        action = order.with_user(self.sales_user).action_cc_textile_open_small_bill_wizard()
        wizard = self.env[action["res_model"]].with_user(self.sales_user).with_context(action["context"]).create({})
        wizard.line_ids.billed_amount = billed_amount
        result = wizard.action_confirm()
        return self.env["cc.textile.small.bill"].browse(result["res_id"])

    def _confirm_action_wizard(self, action, user=None):
        wizard = self.env[action["res_model"]].with_user(user or self.manager).with_context(action.get("context", {})).create({})
        wizard.action_confirm()
        return wizard

    def _cancel_small_bill(self, bill, user=None):
        action = bill.with_user(user or self.manager).action_cancel()
        return self._confirm_action_wizard(action, user=user or self.manager)

    def _cancel_payment(self, payment, user=None):
        action = payment.with_user(user or self.manager).action_cancel()
        return self._confirm_action_wizard(action, user=user or self.manager)

    def test_split_creates_register_and_invoice_uses_billed_amount(self):
        order = self._create_order()

        bill = self._create_small_bill(order, billed_amount=360.0)

        self.assertEqual(bill.total_amount, 240.0)
        self.assertEqual(order.cc_textile_small_bill_total, 240.0)
        self.assertEqual(order.amount_untaxed, 360.0)
        self.assertEqual(order.order_line.price_subtotal, 360.0)
        self.assertEqual(order.order_line.price_unit, 180.0)
        self.assertEqual(order.order_line.cc_textile_billed_amount, 360.0)
        self.assertEqual(order.order_line.cc_textile_small_bill_amount, 240.0)
        invoice = order._create_invoices()
        invoice_line = invoice.invoice_line_ids.filtered(lambda line: line.product_id == self.product)
        self.assertEqual(invoice_line.quantity, 2.0)
        self.assertEqual(invoice_line.price_subtotal, 360.0)
        self.assertEqual(invoice.cc_textile_sale_order_ids, order)
        self.assertEqual(invoice.cc_textile_small_bill_ids, bill)
        self.assertEqual(invoice.cc_textile_small_bill_count, 1)
        self.assertEqual(invoice.cc_textile_small_bill_total, 240.0)
        self.assertEqual(invoice.cc_textile_small_bill_paid_amount, 0.0)
        self.assertEqual(invoice.cc_textile_small_bill_payment_state, "not_paid")

    def test_partial_delivery_invoice_uses_proportional_billed_amount(self):
        order, product = self._create_service_delivery_order()
        self._create_small_bill(order, billed_amount=360.0)
        order.order_line.qty_delivered = 1.0

        invoice = order._create_invoices()
        invoice_line = invoice.invoice_line_ids.filtered(lambda line: line.product_id == product)

        self.assertEqual(invoice_line.quantity, 1.0)
        self.assertEqual(invoice_line.price_subtotal, 180.0)

    def test_cancel_small_bill_restores_sale_order_amount(self):
        order = self._create_order()
        bill = self._create_small_bill(order, billed_amount=360.0)

        self.assertEqual(order.amount_untaxed, 360.0)

        self._cancel_small_bill(bill)

        self.assertEqual(order.amount_untaxed, 600.0)
        self.assertEqual(order.order_line.price_subtotal, 600.0)
        self.assertEqual(order.order_line.price_unit, 300.0)
        self.assertEqual(order.cc_textile_small_bill_total, 0.0)
        self.assertEqual(bill.state, "cancelled")

    def test_small_bill_button_action_is_blocked_after_any_invoice_exists(self):
        order = self._create_order()
        invoice = order._create_invoices()

        self.assertEqual(invoice.state, "draft")
        with self.assertRaises(UserError):
            order.with_user(self.sales_user).action_cc_textile_open_small_bill_wizard()

    def test_cancelled_invoice_does_not_block_small_bill_creation(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.button_cancel()

        action = order.with_user(self.sales_user).action_cc_textile_open_small_bill_wizard()

        self.assertEqual(action["res_model"], "cc.textile.small.bill.split.wizard")

    def test_stale_wizard_cannot_create_small_bill_after_invoice_exists(self):
        order = self._create_order()
        action = order.with_user(self.sales_user).action_cc_textile_open_small_bill_wizard()
        wizard = self.env[action["res_model"]].with_user(self.sales_user).with_context(action["context"]).create({})
        wizard.line_ids.billed_amount = 360.0
        order._create_invoices()

        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_draft_small_bill_does_not_reduce_invoice_and_cannot_confirm_after_invoice(self):
        order = self._create_order()
        bill = self.env["cc.textile.small.bill"].create({
            "sale_order_id": order.id,
            "line_ids": [Command.create({
                "sale_order_line_id": order.order_line.id,
                "original_amount": 600.0,
                "billed_amount": 360.0,
                "small_bill_amount": 240.0,
            })],
        })

        self.assertEqual(order.order_line.cc_textile_small_bill_amount, 0.0)
        invoice = order._create_invoices()
        invoice_line = invoice.invoice_line_ids.filtered(lambda line: line.product_id == self.product)
        self.assertEqual(invoice_line.price_subtotal, 600.0)
        with self.assertRaises(UserError):
            bill.action_confirm()

    def test_small_bill_line_must_belong_to_same_sale_order(self):
        order = self._create_order()
        other_order = self._create_order()

        with self.assertRaises(ValidationError):
            self.env["cc.textile.small.bill"].create({
                "sale_order_id": order.id,
                "line_ids": [Command.create({
                    "sale_order_line_id": other_order.order_line.id,
                    "original_amount": 600.0,
                    "billed_amount": 360.0,
                    "small_bill_amount": 240.0,
                })],
            })

    def test_multiple_confirmed_small_bills_cannot_over_reduce_sale_line(self):
        order = self._create_order()
        self._create_small_bill(order, billed_amount=360.0)
        bill = self.env["cc.textile.small.bill"].create({
            "sale_order_id": order.id,
            "line_ids": [Command.create({
                "sale_order_line_id": order.order_line.id,
                "original_amount": 600.0,
                "billed_amount": 100.0,
                "small_bill_amount": 500.0,
            })],
        })

        with self.assertRaises(ValidationError):
            bill.action_confirm()

    def test_payment_is_blocked_until_small_bill_is_confirmed(self):
        order = self._create_order()
        bill = self.env["cc.textile.small.bill"].create({
            "sale_order_id": order.id,
            "line_ids": [Command.create({
                "sale_order_line_id": order.order_line.id,
                "original_amount": 600.0,
                "billed_amount": 360.0,
                "small_bill_amount": 240.0,
            })],
        })

        with self.assertRaises(ValidationError):
            self.env["cc.textile.small.bill.payment"].create({
                "small_bill_id": bill.id,
                "amount": 100.0,
                "method": "cash",
            })

    def test_confirmed_small_bill_lines_cannot_be_changed(self):
        order = self._create_order()
        bill = self._create_small_bill(order, billed_amount=360.0)

        with self.assertRaises(UserError):
            bill.line_ids.write({"billed_amount": 300.0})
        with self.assertRaises(UserError):
            bill.line_ids.unlink()

    def test_payment_cannot_be_reassigned(self):
        order = self._create_order()
        bill = self._create_small_bill(order, billed_amount=360.0)
        payment = self.env["cc.textile.small.bill.payment"].create({
            "small_bill_id": bill.id,
            "amount": 100.0,
            "method": "cash",
        })
        other_bill = self.env["cc.textile.small.bill"].create({
            "sale_order_id": order.id,
            "line_ids": [Command.create({
                "sale_order_line_id": order.order_line.id,
                "original_amount": 600.0,
                "billed_amount": 500.0,
                "small_bill_amount": 100.0,
            })],
        })
        other_bill.action_confirm()

        with self.assertRaises(UserError):
            payment.write({"small_bill_id": other_bill.id})

    def test_small_bill_split_keeps_delivery_quantity(self):
        order = self._create_order()

        self._create_small_bill(order, billed_amount=360.0)

        move = order.picking_ids.move_ids.filtered(lambda stock_move: stock_move.product_id == self.product)
        self.assertEqual(move.product_uom_qty, 2.0)

    def test_payment_state_updates_from_unpaid_to_partial_to_paid(self):
        order = self._create_order()
        bill = self._create_small_bill(order, billed_amount=360.0)

        self.assertEqual(bill.payment_state, "not_paid")
        self.assertEqual(order.cc_textile_small_bill_payment_state, "not_paid")

        self.env["cc.textile.small.bill.payment"].create({
            "small_bill_id": bill.id,
            "amount": 100.0,
            "method": "cash",
        })
        self.assertEqual(bill.payment_state, "partial")
        self.assertEqual(order.cc_textile_small_bill_payment_state, "partial")

        self.env["cc.textile.small.bill.payment"].create({
            "small_bill_id": bill.id,
            "amount": 140.0,
            "method": "upi",
        })
        self.assertEqual(bill.payment_state, "paid")
        self.assertEqual(bill.state, "done")
        self.assertEqual(order.cc_textile_small_bill_payment_state, "paid")

    def test_split_validation_blocks_invalid_amounts(self):
        order = self._create_order()
        action = order.with_user(self.sales_user).action_cc_textile_open_small_bill_wizard()
        wizard = self.env[action["res_model"]].with_user(self.sales_user).with_context(action["context"]).create({})

        with self.assertRaises(ValidationError):
            wizard.line_ids.billed_amount = -1.0
        with self.assertRaises(ValidationError):
            wizard.line_ids.billed_amount = 601.0

    def test_manager_only_cancel_small_bill_with_confirmation(self):
        order = self._create_order()
        bill = self._create_small_bill(order, billed_amount=360.0)
        payment = self.env["cc.textile.small.bill.payment"].create({
            "small_bill_id": bill.id,
            "amount": 240.0,
            "method": "cash",
        })
        self.assertEqual(bill.state, "done")

        with self.assertRaises(UserError):
            bill.with_user(self.sales_user).action_cancel()

        action = bill.with_user(self.manager).action_cancel()
        self.assertEqual(action["res_model"], "cc.textile.small.bill.cancel.wizard")
        self._confirm_action_wizard(action)
        self.assertEqual(bill.state, "cancelled")
        self.assertEqual(payment.state, "cancelled")
        self.assertEqual(bill.paid_amount, 0.0)

    def test_split_wizard_keeps_required_readonly_fields_on_save(self):
        view = self.env.ref("cc_textile_small_bills.small_bill_split_wizard_view_form")
        arch = etree.fromstring(view.arch_db.encode())

        required_fields = {
            "sale_order_id",
            "currency_id",
            "sale_order_line_id",
            "original_amount",
        }
        for field_name in required_fields:
            field_nodes = arch.xpath(f".//field[@name='{field_name}']")
            self.assertTrue(field_nodes, f"{field_name} is missing from the wizard view")
            self.assertTrue(
                any(node.get("force_save") == "1" for node in field_nodes),
                f"{field_name} must be force-saved so the web client submits wizard defaults",
            )

    def test_invoice_tracks_small_bill_payment_state_and_navigation(self):
        order = self._create_order()
        bill = self._create_small_bill(order, billed_amount=360.0)
        invoice = order._create_invoices()

        self.env["cc.textile.small.bill.payment"].create({
            "small_bill_id": bill.id,
            "amount": 240.0,
            "method": "cash",
        })
        invoice.invalidate_recordset()

        self.assertEqual(invoice.cc_textile_small_bill_payment_state, "paid")
        self.assertEqual(invoice.cc_textile_small_bill_paid_amount, 240.0)

        invoice_action = invoice.action_cc_textile_view_small_bills()
        self.assertEqual(invoice_action["domain"], [("id", "in", bill.ids)])
        self.assertEqual(invoice_action["context"]["default_sale_order_id"], order.id)

        self.assertEqual(bill.invoice_count, 1)
        small_bill_action = bill.action_view_invoices()
        self.assertEqual(small_bill_action["res_id"], invoice.id)

    def test_payment_cancel_reopens_done_small_bill(self):
        order = self._create_order()
        bill = self._create_small_bill(order, billed_amount=360.0)
        first_payment = self.env["cc.textile.small.bill.payment"].create({
            "small_bill_id": bill.id,
            "amount": 100.0,
            "method": "cash",
        })
        self.env["cc.textile.small.bill.payment"].create({
            "small_bill_id": bill.id,
            "amount": 140.0,
            "method": "upi",
        })

        self.assertEqual(bill.state, "done")
        self.assertEqual(bill.payment_state, "paid")

        with self.assertRaises(UserError):
            first_payment.with_user(self.sales_user).action_cancel()

        action = first_payment.with_user(self.manager).action_cancel()
        self.assertEqual(action["res_model"], "cc.textile.small.bill.payment.cancel.wizard")
        self._confirm_action_wizard(action)

        self.assertEqual(first_payment.state, "cancelled")
        self.assertEqual(bill.state, "confirmed")
        self.assertEqual(bill.payment_state, "partial")
        self.assertEqual(bill.paid_amount, 140.0)

    def test_cancel_small_bill_after_invoice_is_blocked(self):
        order = self._create_order()
        bill = self._create_small_bill(order, billed_amount=360.0)
        order._create_invoices()

        action = bill.with_user(self.manager).action_cancel()
        with self.assertRaises(UserError):
            self._confirm_action_wizard(action)

    def test_small_bill_view_no_longer_exposes_close(self):
        view = self.env.ref("cc_textile_small_bills.small_bill_view_form")

        self.assertNotIn("action_close", view.arch_db)
        self.assertNotIn("closed", view.arch_db)
        self.assertIn("done", view.arch_db)
