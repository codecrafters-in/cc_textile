from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval


@tagged("post_install", "-at_install", "cc_textile_small_bills")
class TestSmallBills(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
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
        small_bill_group = cls.env.ref("cc_textile_small_bills.group_small_bills_enabled")
        small_bill_group.write({
            "user_ids": [
                Command.link(cls.env.user.id),
                Command.link(cls.sales_user.id),
                Command.link(cls.manager.id),
            ],
        })
        cls.env.registry.clear_cache("groups")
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

    def _apply_small_bill_discount(self, order, billed_amount=360.0):
        original_amount = sum(order.order_line.filtered(lambda line: not line.display_type).mapped("price_subtotal"))
        discount = (original_amount - billed_amount) / original_amount * 100.0
        order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": discount})
        return discount

    def _create_invoice_with_small_bill(self, order, billed_amount=360.0):
        self._apply_small_bill_discount(order, billed_amount=billed_amount)
        invoice = order._create_invoices()
        bill = order.cc_textile_small_bill_ids.filtered(lambda row: row.state == "confirmed")[:1]
        return bill, invoice

    def _create_small_bill(self, order, billed_amount=360.0):
        bill, _invoice = self._create_invoice_with_small_bill(order, billed_amount=billed_amount)
        return order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")[:1]

    def _create_manual_small_bill(self, order, billed_amount=360.0):
        original_amount = sum(order.order_line.filtered(lambda line: not line.display_type).mapped("price_subtotal"))
        bill = self.env["cc.textile.small.bill"].create({
            "sale_order_id": order.id,
            "line_ids": [Command.create({
                "sale_order_line_id": order.order_line.id,
                "original_amount": original_amount,
                "billed_amount": billed_amount,
                "small_bill_amount": original_amount - billed_amount,
            })],
        })
        bill.action_confirm()
        return bill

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

    def _create_payment_register_wizard(self, invoice):
        if invoice.state == "draft":
            # cc_textile_invoice_auto_delivery (when installed) requires an LR No
            # before an invoice that still has a delivery to validate can be posted.
            if "cc_textile_lr_no" in invoice._fields and not invoice.cc_textile_lr_no:
                invoice.cc_textile_lr_no = "TEST-LR"
            invoice.action_post()
        action = invoice.action_register_payment()
        return self.env[action["res_model"]].with_context(action.get("context", {})).create({})

    def _set_small_bills_enabled(self, enabled):
        group = self.env.ref("cc_textile_small_bills.group_small_bills_enabled")
        users = self.env.user | self.sales_user | self.manager
        command = Command.link(group.id) if enabled else Command.unlink(group.id)
        users.write({"group_ids": [command]})
        if not enabled:
            self.env.cr.execute(
                "DELETE FROM res_groups_users_rel WHERE gid = %s AND uid = ANY(%s)",
                (group.id, users.ids),
            )
        self.env.registry.clear_cache("groups")
        self.env.invalidate_all()

    def test_split_creates_register_and_invoice_uses_billed_amount(self):
        order = self._create_order()

        self._apply_small_bill_discount(order, billed_amount=360.0)

        self.assertFalse(order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed"))
        self.assertEqual(order.cc_textile_small_bill_total, 0.0)
        self.assertEqual(order.amount_untaxed, 360.0)
        self.assertEqual(order.order_line.price_subtotal, 360.0)
        self.assertEqual(order.order_line.price_unit, 300.0)
        self.assertEqual(order.order_line.discount, 40.0)
        self.assertEqual(order.order_line.cc_textile_small_bill_amount, 240.0)
        invoice = order._create_invoices()
        bill = order.cc_textile_small_bill_ids.filtered(lambda row: row.state == "confirmed")[:1]
        self.assertEqual(bill.total_amount, 240.0)
        self.assertEqual(order.cc_textile_small_bill_total, 240.0)
        invoice_line = invoice.invoice_line_ids.filtered(lambda line: line.product_id == self.product)
        self.assertEqual(invoice_line.quantity, 2.0)
        self.assertEqual(invoice_line.price_subtotal, 360.0)
        self.assertEqual(invoice_line.discount, 40.0)
        self.assertEqual(invoice_line.cc_textile_small_bill_amount, 240.0)
        small_invoice = invoice.cc_textile_small_invoice_ids
        self.assertEqual(len(small_invoice), 1)
        self.assertEqual(small_invoice.sale_order_id, order)
        self.assertEqual(small_invoice.account_move_id, invoice)
        self.assertEqual(small_invoice.total_amount, 240.0)
        self.assertEqual(small_invoice.line_ids.small_bill_amount, 240.0)

    def test_discount_can_change_before_invoice_without_creating_small_bill(self):
        order = self._create_order()

        self._apply_small_bill_discount(order, billed_amount=360.0)
        self.assertEqual(order.order_line.discount, 40.0)
        self.assertEqual(order.order_line.cc_textile_small_bill_amount, 240.0)
        self.assertFalse(order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed"))

        order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 30.0})

        self.assertEqual(order.order_line.discount, 30.0)
        self.assertEqual(order.order_line.cc_textile_small_bill_amount, 180.0)
        self.assertFalse(order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed"))

    def test_invoice_creation_uses_latest_discount_value(self):
        order = self._create_order()
        self._apply_small_bill_discount(order, billed_amount=360.0)
        order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 30.0})

        invoice = order._create_invoices()
        invoice_line = invoice.invoice_line_ids.filtered(lambda line: line.product_id == self.product)
        bill = order.cc_textile_small_bill_ids.filtered(lambda row: row.state == "confirmed")[:1]

        self.assertEqual(bill.total_amount, 180.0)
        self.assertEqual(invoice_line.cc_textile_small_bill_amount, 180.0)
        self.assertEqual(invoice.cc_textile_small_invoice_ids.total_amount, 180.0)

    def test_partial_delivery_invoice_uses_proportional_billed_amount(self):
        order, product = self._create_service_delivery_order()
        self._apply_small_bill_discount(order, billed_amount=360.0)
        order.order_line.qty_delivered = 1.0

        invoice = order._create_invoices()
        invoice_line = invoice.invoice_line_ids.filtered(lambda line: line.product_id == product)

        self.assertEqual(invoice_line.quantity, 1.0)
        self.assertEqual(invoice_line.price_subtotal, 180.0)

    def test_cancel_small_bill_restores_sale_order_amount(self):
        order = self._create_order()
        bill = self._create_manual_small_bill(order, billed_amount=360.0)

        self.assertEqual(order.amount_untaxed, 360.0)

        self._cancel_small_bill(bill)

        self.assertEqual(order.amount_untaxed, 600.0)
        self.assertEqual(order.order_line.price_subtotal, 600.0)
        self.assertEqual(order.order_line.price_unit, 300.0)
        self.assertEqual(order.order_line.discount, 0.0)
        self.assertEqual(order.cc_textile_small_bill_discount, 0.0)
        self.assertEqual(order.cc_textile_small_bill_total, 0.0)
        self.assertEqual(bill.state, "cancelled")

    def test_small_bill_discount_is_blocked_after_any_invoice_exists(self):
        order = self._create_order()
        invoice = order._create_invoices()

        self.assertEqual(invoice.state, "draft")
        with self.assertRaises(UserError):
            order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 30.0})

    def test_cancelled_invoice_does_not_block_small_bill_creation(self):
        order = self._create_order()
        invoice = order._create_invoices()
        invoice.button_cancel()

        order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 30.0})

        self.assertEqual(order.cc_textile_small_bill_total, 0.0)
        self.assertEqual(order.order_line.cc_textile_small_bill_amount, 180.0)

    def test_existing_invoice_blocks_later_small_bill_discount_change(self):
        order = self._create_order()
        order._create_invoices()

        with self.assertRaises(UserError):
            order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 40.0})

    def test_existing_invoice_blocks_line_discount_change_for_small_bill_order(self):
        order = self._create_order()
        self._create_invoice_with_small_bill(order, billed_amount=360.0)

        with self.assertRaises(UserError):
            order.order_line.with_user(self.sales_user).write({"discount": 30.0})

    def test_draft_small_bill_blocks_invoice_creation(self):
        order = self._create_order()
        order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 40.0})
        bill = self.env["cc.textile.small.bill"].create({
            "sale_order_id": order.id,
            "line_ids": [Command.create({
                "sale_order_line_id": order.order_line.id,
                "original_amount": 600.0,
                "billed_amount": 360.0,
                "small_bill_amount": 240.0,
            })],
        })

        with self.assertRaises(UserError):
            order._create_invoices()
        self.assertEqual(bill.state, "draft")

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
        self._create_manual_small_bill(order, billed_amount=360.0)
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

    def test_sale_level_small_bill_payment_is_disabled(self):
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

        with self.assertRaises(UserError):
            self.env["cc.textile.small.bill.payment"].create({
                "small_bill_id": bill.id,
                "amount": 100.0,
                "method": "cash",
            })

    def test_confirmed_small_bill_lines_cannot_be_changed(self):
        order = self._create_order()
        bill = self._create_manual_small_bill(order, billed_amount=360.0)

        with self.assertRaises(UserError):
            bill.line_ids.write({"billed_amount": 300.0})
        with self.assertRaises(UserError):
            bill.line_ids.unlink()

    def test_active_small_bill_blocks_header_discount_changes(self):
        order = self._create_order()
        self._create_manual_small_bill(order, billed_amount=360.0)

        with self.assertRaises(UserError):
            order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 30.0})

    def test_small_bill_discount_keeps_delivery_quantity(self):
        order = self._create_order()

        self._create_small_bill(order, billed_amount=360.0)

        move = order.picking_ids.move_ids.filtered(lambda stock_move: stock_move.product_id == self.product)
        self.assertEqual(move.product_uom_qty, 2.0)

    def test_small_invoice_payment_state_updates_from_unpaid_to_partial_to_paid(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        self.assertEqual(small_invoice.payment_state, "not_paid")

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 100.0,
            "method": "cash",
        })
        self.assertEqual(small_invoice.payment_state, "partial")

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 140.0,
            "method": "upi",
        })
        self.assertEqual(small_invoice.payment_state, "paid")
        self.assertEqual(small_invoice.state, "done")

    def test_discount_validation_blocks_invalid_percentages(self):
        order = self._create_order()

        with self.assertRaises(ValidationError):
            order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": -1.0})
        with self.assertRaises(ValidationError):
            order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 101.0})

    def test_manager_only_cancel_small_bill_with_confirmation(self):
        order = self._create_order()
        bill = self._create_manual_small_bill(order, billed_amount=360.0)
        self.assertEqual(bill.state, "confirmed")

        with self.assertRaises(UserError):
            bill.with_user(self.sales_user).action_cancel()

        action = bill.with_user(self.manager).action_cancel()
        self.assertEqual(action["res_model"], "cc.textile.small.bill.cancel.wizard")
        self._confirm_action_wizard(action)
        self.assertEqual(bill.state, "cancelled")

    def test_sale_order_view_exposes_header_discount_not_split_button(self):
        view = self.env.ref("cc_textile_small_bills.sale_order_view_form_small_bills")

        self.assertIn("cc_textile_small_bill_discount", view.arch_db)
        self.assertIn("cc_textile_small_bill_amount", view.arch_db)
        self.assertIn('name="action_cc_textile_view_small_bills"', view.arch_db)
        self.assertIn('data-hotkey="q"', view.arch_db)
        self.assertIn('groups="cc_textile_small_bills.group_small_bills_enabled"', view.arch_db)
        self.assertNotIn("cc_textile_billed_amount", view.arch_db)
        self.assertNotIn("action_cc_textile_open_small_bill_wizard", view.arch_db)

    def test_invoice_line_view_exposes_readonly_small_bill_amount(self):
        view = self.env.ref("cc_textile_small_bills.account_move_view_form_small_bills")

        self.assertIn("cc_textile_small_bill_amount", view.arch_db)
        self.assertIn("parent.cc_textile_small_invoice_count == 0", view.arch_db)
        self.assertIn("action_cc_textile_view_small_invoices", view.arch_db)
        self.assertIn("cc_textile_small_invoice_payment_state", view.arch_db)
        self.assertIn('groups="cc_textile_small_bills.group_small_bills_enabled"', view.arch_db)
        self.assertIn("decoration-success=\"cc_textile_small_invoice_payment_state == 'paid'\"", view.arch_db)
        self.assertIn("decoration-danger=\"cc_textile_small_invoice_payment_state == 'not_paid'\"", view.arch_db)
        self.assertIn('data-hotkey="q"', view.arch_db)
        self.assertNotIn("action_cc_textile_view_small_bills", view.arch_db)

    def test_invoice_list_view_shows_small_bill_payment_status(self):
        view = self.env.ref("cc_textile_small_bills.account_move_view_invoice_list_small_bill_status")

        self.assertIn("cc_textile_small_invoice_count", view.arch_db)
        self.assertIn("cc_textile_small_invoice_payment_state", view.arch_db)
        self.assertIn('string="Small Bill Paid"', view.arch_db)
        self.assertIn('groups="cc_textile_small_bills.group_small_bills_enabled"', view.arch_db)
        self.assertIn('widget="badge"', view.arch_db)
        self.assertIn("decoration-success=\"cc_textile_small_invoice_payment_state == 'paid'\"", view.arch_db)
        self.assertIn("decoration-danger=\"cc_textile_small_invoice_payment_state == 'not_paid'\"", view.arch_db)

    def test_small_bill_form_links_back_to_sale_order_with_shortcut(self):
        view = self.env.ref("cc_textile_small_bills.small_bill_view_form")

        self.assertIn('name="action_view_sale_order"', view.arch_db)
        self.assertIn('data-hotkey="q"', view.arch_db)
        self.assertIn('<span class="o_stat_text">Sale Order</span>', view.arch_db)
        self.assertIn('name="sale_order_line_id"', view.arch_db)
        self.assertIn('column_invisible="True"', view.arch_db)

    def test_payment_wizard_small_bill_mode_keeps_only_amount_context(self):
        view = self.env.ref("cc_textile_small_bills.account_payment_register_view_form_small_bill")

        self.assertIn("cc_textile_is_small_bill_payment", view.arch_db)
        self.assertIn('groups="cc_textile_small_bills.group_small_bills_enabled"', view.arch_db)
        self.assertIn("cc_textile_is_small_bill_payment</attribute>", view.arch_db)
        self.assertIn("cc_textile_is_small_bill_payment or not installments_switch_html", view.arch_db)
        self.assertIn("cc_textile_is_small_bill_payment or not can_edit_wizard", view.arch_db)
        self.assertIn('string="Small Invoice Amount"', view.arch_db)
        self.assertNotIn("cc_textile_small_invoice_total", view.arch_db)
        self.assertNotIn("cc_textile_small_invoice_paid_amount", view.arch_db)
        self.assertNotIn("cc_textile_small_invoice_payment_state", view.arch_db)

    def test_small_invoice_form_shows_payment_state_ribbons(self):
        view = self.env.ref("cc_textile_small_bills.small_invoice_view_form")

        self.assertIn('name="action_view_invoice"', view.arch_db)
        self.assertIn('data-hotkey="q"', view.arch_db)
        self.assertIn('<span class="o_stat_text">Invoice</span>', view.arch_db)
        self.assertIn('title="Paid"', view.arch_db)
        self.assertIn('title="Partially Paid"', view.arch_db)
        self.assertIn('title="Not Paid"', view.arch_db)
        self.assertIn("payment_state != 'paid'", view.arch_db)
        self.assertIn("payment_state != 'partial'", view.arch_db)
        self.assertIn("payment_state != 'not_paid'", view.arch_db)

    def test_invoice_links_to_small_invoice_and_source_bill_invoice(self):
        order = self._create_order()
        bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)

        small_invoice = invoice.cc_textile_small_invoice_ids
        self.assertEqual(small_invoice.payment_state, "not_paid")
        self.assertEqual(invoice.cc_textile_small_invoice_payment_state, "not_paid")
        small_invoice_payment = self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 240.0,
            "method": "cash",
        })
        self.assertEqual(small_invoice_payment.state, "active")
        self.assertEqual(small_invoice.payment_state, "paid")
        self.assertEqual(invoice.cc_textile_small_invoice_payment_state, "paid")
        self.assertEqual(small_invoice.state, "done")
        small_invoice_action = invoice.action_cc_textile_view_small_invoices()
        self.assertEqual(small_invoice_action["res_id"], small_invoice.id)
        self.assertEqual(small_invoice_action["view_mode"], "form")
        self.assertEqual(small_invoice_action["views"], [(False, "form")])
        self.assertNotIn("domain", small_invoice_action)
        self.assertEqual(small_invoice_action["context"]["default_sale_order_id"], order.id)

        small_bill_action = order.action_cc_textile_view_small_bills()
        self.assertEqual(small_bill_action["res_id"], bill.id)
        self.assertEqual(small_bill_action["view_mode"], "form")
        self.assertEqual(small_bill_action["views"], [(False, "form")])
        self.assertNotIn("domain", small_bill_action)

        self.assertEqual(bill.invoice_count, 1)
        small_bill_action = bill.action_view_invoices()
        self.assertEqual(small_bill_action["res_id"], invoice.id)

    def test_invoice_payment_wizard_shows_small_invoice_amounts(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        wizard = self._create_payment_register_wizard(invoice)
        standard_payment_amount = wizard.amount

        self.assertFalse(wizard.cc_textile_is_small_bill_payment)
        self.assertTrue(wizard.cc_textile_show_small_bill_payment)
        self.assertEqual(wizard.cc_textile_small_invoice_total, 240.0)
        self.assertEqual(wizard.cc_textile_small_invoice_paid_amount, 0.0)
        self.assertEqual(wizard.cc_textile_small_invoice_remaining_amount, 240.0)
        self.assertEqual(wizard.cc_textile_small_invoice_payment_state, "not_paid")
        self.assertEqual(wizard.amount, invoice.amount_residual)
        wizard.cc_textile_is_small_bill_payment = True
        wizard._onchange_cc_textile_is_small_bill_payment()
        self.assertEqual(wizard.amount, 240.0)
        wizard.cc_textile_is_small_bill_payment = False
        wizard._onchange_cc_textile_is_small_bill_payment()
        self.assertEqual(wizard.amount, standard_payment_amount)

    def test_invoice_payment_wizard_can_pay_small_invoice_without_account_payment(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids
        wizard = self._create_payment_register_wizard(invoice)
        account_payment_count = self.env["account.payment"].search_count([])

        wizard.cc_textile_is_small_bill_payment = True
        wizard._onchange_cc_textile_is_small_bill_payment()
        self.assertEqual(wizard.amount, 240.0)
        action = wizard.action_create_payments()

        self.assertEqual(action["res_model"], "cc.textile.small.invoice")
        self.assertEqual(action["res_id"], small_invoice.id)
        self.assertEqual(small_invoice.paid_amount, 240.0)
        self.assertEqual(small_invoice.remaining_amount, 0.0)
        self.assertEqual(small_invoice.payment_state, "paid")
        self.assertEqual(small_invoice.state, "done")
        self.assertEqual(self.env["account.payment"].search_count([]), account_payment_count)

    def test_invoice_payment_wizard_allows_editing_small_invoice_amount(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        wizard = self._create_payment_register_wizard(invoice)
        wizard.cc_textile_is_small_bill_payment = True
        wizard._onchange_cc_textile_is_small_bill_payment()
        wizard.amount = 100.0
        wizard.action_create_payments()

        self.assertEqual(small_invoice.paid_amount, 100.0)
        self.assertEqual(small_invoice.remaining_amount, 140.0)
        self.assertEqual(small_invoice.payment_state, "partial")
        self.assertEqual(small_invoice.state, "confirmed")

        wizard = self._create_payment_register_wizard(invoice)
        wizard.cc_textile_is_small_bill_payment = True
        wizard._onchange_cc_textile_is_small_bill_payment()
        self.assertEqual(wizard.amount, 140.0)
        wizard.action_create_payments()

        self.assertEqual(small_invoice.paid_amount, 240.0)
        self.assertEqual(small_invoice.remaining_amount, 0.0)
        self.assertEqual(small_invoice.payment_state, "paid")
        self.assertEqual(small_invoice.state, "done")

    def test_invoice_payment_wizard_standard_flow_still_creates_account_payment(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        wizard = self._create_payment_register_wizard(invoice)
        account_payment_count = self.env["account.payment"].search_count([])

        self.assertFalse(wizard.cc_textile_is_small_bill_payment)
        action = wizard.action_create_payments()

        self.assertEqual(action["res_model"], "account.payment")
        self.assertEqual(self.env["account.payment"].search_count([]), account_payment_count + 1)
        self.assertFalse(invoice.cc_textile_small_invoice_ids.payment_ids)

    def test_small_bill_receivable_report_keeps_paid_invoice_with_unpaid_small_invoice(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)

        self._create_payment_register_wizard(invoice).action_create_payments()

        report = self.env.ref("cc_textile_small_bills.small_bill_receivable_report")
        options = report.get_options({
            "date": {
                "date_from": False,
                "date_to": fields.Date.to_string(fields.Date.context_today(self.env.user)),
                "filter": "custom",
                "mode": "single",
            },
        })
        handler = self.env[report.custom_handler_model_name]
        rows = handler._get_small_bill_receivable_rows(report, options, "move_id")
        invoice_rows = [row for row in rows if row["grouping_key"] == invoice.id]

        self.assertEqual(len(invoice_rows), 1)
        self.assertEqual(invoice_rows[0]["original_due"], 0.0)
        self.assertEqual(invoice_rows[0]["small_bill_due"], 240.0)
        self.assertEqual(invoice_rows[0]["total_due"], 240.0)

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": invoice.cc_textile_small_invoice_ids.id,
            "amount": 240.0,
            "method": "cash",
        })
        rows = handler._get_small_bill_receivable_rows(report, options, "move_id")
        self.assertFalse([row for row in rows if row["grouping_key"] == invoice.id])

    def test_small_invoice_can_be_paid_after_real_invoice_is_paid(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        self._create_payment_register_wizard(invoice).action_create_payments()
        small_invoice = invoice.cc_textile_small_invoice_ids

        action = small_invoice.action_register_payment()
        payment = self.env[action["res_model"]].with_context(action.get("context", {})).create({})

        self.assertEqual(payment.amount, 240.0)
        self.assertEqual(small_invoice.payment_state, "paid")
        self.assertEqual(small_invoice.state, "done")

    def test_invoice_payment_wizard_shows_zero_due_after_small_invoice_paid(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 240.0,
            "method": "cash",
        })

        wizard = self._create_payment_register_wizard(invoice)

        self.assertEqual(wizard.cc_textile_small_invoice_paid_amount, 240.0)
        self.assertEqual(wizard.cc_textile_small_invoice_remaining_amount, 0.0)
        self.assertEqual(wizard.cc_textile_small_invoice_payment_state, "paid")
        self.assertEqual(wizard.amount, invoice.amount_residual)

    def test_payment_cancel_reopens_done_small_invoice(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids
        first_payment = self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 100.0,
            "method": "cash",
        })
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 140.0,
            "method": "upi",
        })

        self.assertEqual(small_invoice.state, "done")
        self.assertEqual(small_invoice.payment_state, "paid")

        with self.assertRaises(UserError):
            first_payment.with_user(self.sales_user).action_cancel()
        with self.assertRaises(UserError):
            first_payment.with_user(self.sales_user).write({"state": "cancelled"})

        action = first_payment.with_user(self.manager).action_cancel()
        self.assertEqual(action["res_model"], "cc.textile.small.invoice.payment.cancel.wizard")
        self._confirm_action_wizard(action)

        self.assertEqual(first_payment.state, "cancelled")
        self.assertEqual(small_invoice.state, "confirmed")
        self.assertEqual(small_invoice.payment_state, "partial")
        self.assertEqual(small_invoice.paid_amount, 140.0)

    def test_small_invoice_snapshot_is_not_manually_editable(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        with self.assertRaises(UserError):
            self.env["cc.textile.small.invoice"].create({
                "account_move_id": invoice.id,
                "sale_order_id": order.id,
            })
        with self.assertRaises(UserError):
            small_invoice.write({"sale_order_id": order.id})
        with self.assertRaises(UserError):
            small_invoice.line_ids.write({"small_bill_amount": 10.0})
        with self.assertRaises(UserError):
            self.env["cc.textile.small.invoice.line"].create({
                "small_invoice_id": small_invoice.id,
                "name": "Manual line",
                "small_bill_amount": 10.0,
            })

    def test_cancel_small_bill_after_invoice_is_blocked(self):
        order = self._create_order()
        bill, _invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)

        action = bill.with_user(self.manager).action_cancel()
        with self.assertRaises(UserError):
            self._confirm_action_wizard(action)

    def test_small_bill_view_no_longer_exposes_close(self):
        view = self.env.ref("cc_textile_small_bills.small_bill_view_form")

        self.assertNotIn("action_close", view.arch_db)
        self.assertNotIn("closed", view.arch_db)
        self.assertNotIn("done", view.arch_db)

    def test_small_bill_access_group_is_manual_not_implied(self):
        group = self.env.ref("cc_textile_small_bills.group_small_bills_enabled")
        sales_group = self.env.ref("sales_team.group_sale_salesman")
        sales_manager_group = self.env.ref("sales_team.group_sale_manager")

        self._set_small_bills_enabled(False)
        self.assertFalse(self.env["res.config.settings"]._cc_textile_small_bills_enabled())
        self.assertNotIn(group, sales_group.all_implied_ids)
        self.assertNotIn(group, sales_manager_group.all_implied_ids)

        self._set_small_bills_enabled(True)
        self.assertTrue(self.env["res.config.settings"]._cc_textile_small_bills_enabled())
        self.assertNotIn(group, sales_group.implied_ids)
        self.assertNotIn(group, sales_manager_group.implied_ids)

    def test_small_bill_group_is_visible_as_manual_user_access_right(self):
        group = self.env.ref("cc_textile_small_bills.group_small_bills_enabled")
        hierarchy = self.env["res.groups"]._get_view_group_hierarchy()

        self.assertIn(group.id, hierarchy["groups"])
        self.assertIn(group.id, hierarchy["privileges"][group.privilege_id.id]["group_ids"])

    def test_small_bill_menus_are_not_installed(self):
        self.assertFalse(self.env.ref("cc_textile_small_bills.menu_small_bills", raise_if_not_found=False))
        self.assertFalse(self.env.ref("cc_textile_small_bills.menu_small_invoices", raise_if_not_found=False))

    def test_small_bill_receivable_report_menu_is_group_restricted(self):
        group = self.env.ref("cc_textile_small_bills.group_small_bills_enabled")
        menu = self.env.ref("cc_textile_small_bills.menu_small_bill_receivable_report")
        action = self.env.ref("cc_textile_small_bills.action_small_bill_receivable_report")
        report = self.env.ref("cc_textile_small_bills.small_bill_receivable_report")

        self.assertEqual(menu.group_ids, group)
        self.assertEqual(action.tag, "account_report")
        self.assertEqual(safe_eval(action.context)["report_id"], report.id)

    def test_disabled_feature_blocks_small_bill_flow_but_keeps_standard_payment_flow(self):
        order = self._create_order()
        self._set_small_bills_enabled(False)

        with self.assertRaises(UserError):
            order.with_user(self.sales_user).write({"cc_textile_small_bill_discount": 30.0})
        with self.assertRaises(UserError):
            self.env["cc.textile.small.bill"].create({
                "sale_order_id": order.id,
                "line_ids": [Command.create({
                    "sale_order_line_id": order.order_line.id,
                    "original_amount": 600.0,
                    "billed_amount": 420.0,
                    "small_bill_amount": 180.0,
                })],
            })

        invoice = order._create_invoices()
        wizard = self._create_payment_register_wizard(invoice)
        action = wizard.action_create_payments()

        self.assertEqual(action["res_model"], "account.payment")
        self.assertFalse(wizard.cc_textile_show_small_bill_payment)

    def test_small_bill_refs_on_order_and_invoice(self):
        order = self._create_order()
        bill, invoice = self._create_invoice_with_small_bill(order)

        self.assertTrue(bill.name)
        self.assertIn(bill.name, order.cc_textile_small_bill_ref)
        found = self.env["sale.order"].search([
            ("cc_textile_small_bill_ref", "ilike", bill.name),
        ])
        self.assertIn(order, found)

        small_invoice = invoice.cc_textile_small_invoice_ids.filtered(
            lambda row: row.state in ("confirmed", "done")
        )[:1]
        self.assertTrue(small_invoice.name)
        self.assertIn(small_invoice.name, invoice.cc_textile_small_invoice_ref)
        found_moves = self.env["account.move"].search([
            ("cc_textile_small_invoice_ref", "ilike", small_invoice.name),
        ])
        self.assertIn(invoice, found_moves)

    def test_small_bill_ref_cleared_when_bill_cancelled(self):
        order = self._create_order()
        bill = self._create_manual_small_bill(order)

        self.assertIn(bill.name, order.cc_textile_small_bill_ref)
        self._cancel_small_bill(bill, user=self.manager)
        self.assertFalse(order.cc_textile_small_bill_ref)

    def _deduction_type(self, xmlid):
        return self.env.ref(f"cc_textile_small_bills.{xmlid}")

    def test_deduction_types_are_seeded(self):
        names = set(self.env["cc.textile.small.bill.deduction.type"].search([]).mapped("name"))
        self.assertIn("Discount", names)
        self.assertIn("Aadat / Agadia", names)

    def test_payment_with_deductions_settles_small_invoice(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        payment = self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 200.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 30.0}),
                Command.create({"type_id": self._deduction_type("deduction_type_discount").id, "amount": 10.0}),
            ],
        })

        self.assertEqual(payment.deduction_total, 40.0)
        self.assertEqual(payment.settled_amount, 240.0)
        self.assertEqual(small_invoice.paid_amount, 200.0)
        self.assertEqual(small_invoice.deduction_amount, 40.0)
        self.assertEqual(small_invoice.settled_amount, 240.0)
        self.assertEqual(small_invoice.remaining_amount, 0.0)
        self.assertEqual(small_invoice.payment_state, "paid")
        self.assertEqual(small_invoice.state, "done")

        # The bill exposes every deduction line with its reason (type) for review.
        self.assertEqual(len(small_invoice.deduction_ids), 2)
        self.assertEqual(
            small_invoice.deduction_ids.mapped("type_id"),
            self._deduction_type("deduction_type_aadat") | self._deduction_type("deduction_type_discount"),
        )
        self.assertEqual(sum(small_invoice.deduction_ids.mapped("amount")), 40.0)

    def test_pure_discount_payment_closes_small_invoice(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 0.0,
            "method": "other",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_discount").id, "amount": 240.0}),
            ],
        })

        self.assertEqual(small_invoice.paid_amount, 0.0)
        self.assertEqual(small_invoice.deduction_amount, 240.0)
        self.assertEqual(small_invoice.remaining_amount, 0.0)
        self.assertEqual(small_invoice.payment_state, "paid")
        self.assertEqual(small_invoice.state, "done")

    def test_payment_plus_deductions_cannot_exceed_total(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        with self.assertRaises(ValidationError):
            self.env["cc.textile.small.invoice.payment"].create({
                "small_invoice_id": small_invoice.id,
                "amount": 240.0,
                "method": "cash",
                "deduction_ids": [
                    Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 40.0}),
                ],
            })

    def test_empty_payment_without_amount_or_deduction_is_blocked(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        with self.assertRaises(ValidationError):
            self.env["cc.textile.small.invoice.payment"].create({
                "small_invoice_id": small_invoice.id,
                "amount": 0.0,
                "method": "cash",
            })

    def test_deduction_amount_must_be_positive(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids

        with self.assertRaises(ValidationError):
            self.env["cc.textile.small.invoice.payment"].create({
                "small_invoice_id": small_invoice.id,
                "amount": 100.0,
                "method": "cash",
                "deduction_ids": [
                    Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 0.0}),
                ],
            })

    def test_cancel_payment_with_deductions_reopens_small_invoice(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids
        payment = self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 200.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 40.0}),
            ],
        })
        self.assertEqual(small_invoice.state, "done")

        self._cancel_payment(payment)

        self.assertEqual(payment.state, "cancelled")
        self.assertEqual(small_invoice.paid_amount, 0.0)
        self.assertEqual(small_invoice.deduction_amount, 0.0)
        self.assertEqual(small_invoice.remaining_amount, 240.0)
        self.assertEqual(small_invoice.payment_state, "not_paid")
        self.assertEqual(small_invoice.state, "confirmed")

    def test_small_bill_receivable_report_counts_deductions_as_settled(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids
        # Pay the accounting (WT) side in full so only the CH side can remain.
        self._create_payment_register_wizard(invoice).action_create_payments()

        report = self.env.ref("cc_textile_small_bills.small_bill_receivable_report")
        options = report.get_options({
            "date": {
                "date_from": False,
                "date_to": fields.Date.to_string(fields.Date.context_today(self.env.user)),
                "filter": "custom",
                "mode": "single",
            },
        })
        handler = self.env[report.custom_handler_model_name]
        rows = handler._get_small_bill_receivable_rows(report, options, "move_id")
        invoice_rows = [row for row in rows if row["grouping_key"] == invoice.id]
        self.assertEqual(len(invoice_rows), 1)
        self.assertEqual(invoice_rows[0]["small_bill_due"], 240.0)

        # Settle the CH side with cash + a deduction; the report drops the fully-settled bill.
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 200.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 40.0}),
            ],
        })
        rows = handler._get_small_bill_receivable_rows(report, options, "move_id")
        self.assertFalse([row for row in rows if row["grouping_key"] == invoice.id])

    # ------------------------------------------------------------------
    # Full cash (CH) orders
    # ------------------------------------------------------------------
    def _create_full_cash_order(self, qty=2.0, price=300.0, confirm=True):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "partner_invoice_id": self.partner.id,
            "partner_shipping_id": self.partner.id,
            "user_id": self.sales_user.id,
            "cc_textile_full_cash": True,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": qty,
                "price_unit": price,
                "tax_ids": [Command.clear()],
            })],
        })
        if confirm:
            order.action_confirm()
        return order

    def _create_cash_bill(self, order, lr_no="LR-CASH-1"):
        action = order.action_cc_textile_create_cash_bill()
        wizard = self.env[action["res_model"]].with_context(action.get("context", {})).create({
            "lr_no": lr_no,
        })
        wizard.action_confirm()
        return order._cc_textile_standalone_small_invoices()

    def test_full_cash_order_uses_ch_sequence_and_full_discount(self):
        order = self._create_full_cash_order(confirm=False)
        self.assertTrue(order.name.startswith("CHO/"))
        self.assertEqual(order.cc_textile_small_bill_discount, 100.0)
        self.assertEqual(order.order_line.discount, 100.0)
        self.assertEqual(order.amount_total, 0.0)

    def test_full_cash_order_shows_cash_bill_total(self):
        order = self._create_full_cash_order(confirm=False)
        self.assertEqual(order.amount_total, 0.0)
        self.assertEqual(order.cc_textile_cash_bill_total, 600.0)
        order.action_confirm()
        self._create_cash_bill(order)
        self.assertEqual(order.cc_textile_cash_bill_total, 600.0)

    def test_cash_orders_action_uses_its_own_list(self):
        cash_list = self.env.ref("cc_textile_small_bills.sale_order_view_tree_cash_orders")
        self.assertEqual(self.env.ref("cc_textile_small_bills.action_cc_textile_cash_orders").view_id, cash_list)
        arch = self.env["sale.order"].get_view(cash_list.id, "list")["arch"]
        self.assertIn('name="cc_textile_cash_bill_total"', arch)
        standard_arch = self.env["sale.order"].get_view(self.env.ref("sale.view_order_tree").id, "list")["arch"]
        self.assertNotIn("cc_textile_cash_bill_total", standard_arch)

    def test_full_cash_flag_swaps_and_restores_sequence(self):
        order = self.env["sale.order"].create({
            "partner_id": self.partner.id,
            "user_id": self.sales_user.id,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_uom_qty": 1.0,
                "price_unit": 300.0,
                "tax_ids": [Command.clear()],
            })],
        })
        regular_name = order.name
        self.assertFalse(regular_name.startswith("CHO/"))
        order.with_user(self.sales_user).write({"cc_textile_full_cash": True})
        self.assertTrue(order.name.startswith("CHO/"))
        self.assertEqual(order.cc_textile_regular_name, regular_name)
        self.assertEqual(order.cc_textile_small_bill_discount, 100.0)
        order.with_user(self.sales_user).write({"cc_textile_full_cash": False})
        self.assertEqual(order.name, regular_name)
        self.assertEqual(order.cc_textile_small_bill_discount, 0.0)
        self.assertFalse(order.cc_textile_regular_name)

    def test_full_cash_flag_locked_after_confirmation(self):
        order = self._create_full_cash_order()
        with self.assertRaises(UserError):
            order.write({"cc_textile_full_cash": False})

    def test_full_cash_order_blocks_invoice_creation(self):
        order = self._create_full_cash_order()
        self.assertEqual(order.invoice_status, "no")
        with self.assertRaises(UserError):
            order._create_invoices()
        self.assertFalse(order.invoice_ids)

    def test_full_cash_bill_creates_register_cash_invoice_and_delivers(self):
        order = self._create_full_cash_order()
        delivery = order.picking_ids
        self.assertEqual(len(delivery), 1)
        self.assertNotEqual(delivery.state, "done")
        quant_before = self.product.qty_available

        cash_invoice = self._create_cash_bill(order)

        # No accounting document anywhere.
        self.assertFalse(order.invoice_ids)
        # Small bill register entry carries the full order value.
        bill = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
        self.assertEqual(len(bill), 1)
        self.assertEqual(bill.total_amount, 600.0)
        # Standalone cash invoice snapshot.
        self.assertEqual(len(cash_invoice), 1)
        self.assertTrue(cash_invoice.cc_textile_is_standalone)
        self.assertFalse(cash_invoice.account_move_id)
        self.assertEqual(cash_invoice.total_amount, 600.0)
        self.assertEqual(cash_invoice.partner_id, self.partner)
        self.assertEqual(cash_invoice.small_bill_id, bill)
        self.assertEqual(cash_invoice.cc_textile_lr_no, "LR-CASH-1")
        self.assertTrue(cash_invoice.invoice_date)
        # Confirming the cash bill confirmed the delivery and moved stock.
        self.assertEqual(delivery.state, "done")
        self.product.invalidate_recordset(["qty_available"])
        self.assertEqual(self.product.qty_available, quant_before - 2.0)
        # Only one cash bill per order.
        with self.assertRaises(UserError):
            self._create_cash_bill(order)

    def test_full_cash_bill_requires_lr_no_with_pending_delivery(self):
        order = self._create_full_cash_order()
        action = order.action_cc_textile_create_cash_bill()
        wizard = self.env[action["res_model"]].with_context(action.get("context", {})).create({})
        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_full_cash_invoice_payment_settles_like_ch(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)
        self.assertEqual(cash_invoice.payment_state, "not_paid")
        self.assertIn(cash_invoice, self.partner._cc_textile_outstanding_small_invoices())

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 400.0,
            "method": "cash",
        })
        self.assertEqual(cash_invoice.payment_state, "partial")
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 150.0,
            "method": "upi",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 50.0}),
            ],
        })
        self.assertEqual(cash_invoice.payment_state, "paid")
        self.assertEqual(cash_invoice.state, "done")
        self.assertNotIn(cash_invoice, self.partner._cc_textile_outstanding_small_invoices())

    def test_full_cash_cancel_bill_cancels_cash_invoice(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)
        bill = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
        self._cancel_small_bill(bill)
        self.assertEqual(bill.state, "cancelled")
        self.assertEqual(cash_invoice.state, "cancelled")
        # The order stays a full-cash order at 100% so it can be re-billed.
        self.assertTrue(order.cc_textile_full_cash)
        self.assertEqual(order.cc_textile_small_bill_discount, 100.0)
        recreated = self._create_cash_bill(order)
        self.assertEqual(recreated.total_amount, 600.0)

    def test_full_cash_cancel_bill_blocked_when_cash_invoice_paid(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 100.0,
            "method": "cash",
        })
        bill = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
        with self.assertRaises(UserError):
            self._cancel_small_bill(bill)

    def test_full_cash_receivable_report_includes_cash_bill(self):
        order = self._create_full_cash_order()
        cash_invoice = self._create_cash_bill(order)
        report = self.env.ref("cc_textile_small_bills.small_bill_receivable_report")
        options = report.get_options({
            "date": {
                "date_from": False,
                "date_to": fields.Date.to_string(fields.Date.context_today(self.env.user)),
                "filter": "custom",
                "mode": "single",
            },
        })
        handler = self.env[report.custom_handler_model_name]
        rows = handler._get_small_bill_receivable_rows(report, options, "partner_id")
        partner_rows = [row for row in rows if row["grouping_key"] == self.partner.id]
        self.assertEqual(len(partner_rows), 1)
        self.assertEqual(partner_rows[0]["small_bill_due"], 600.0)

        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": cash_invoice.id,
            "amount": 600.0,
            "method": "cash",
        })
        rows = handler._get_small_bill_receivable_rows(report, options, "partner_id")
        self.assertFalse([row for row in rows if row["grouping_key"] == self.partner.id])

    def test_full_cash_orders_excluded_from_standard_sale_actions(self):
        for action_xmlid in ("sale.action_orders", "sale.action_quotations_with_onboarding"):
            action = self.env.ref(action_xmlid)
            self.assertIn("cc_textile_full_cash", action.domain or "")
        ch_action = self.env.ref("cc_textile_small_bills.action_cc_textile_cash_orders")
        self.assertIn("cc_textile_full_cash", ch_action.domain)

    def test_receivable_report_splits_multi_customer_entry(self):
        """An opening-balance entry holds many customers: each keeps its own amount."""
        other = self.env["res.partner"].create({"name": "Second Opening Customer"})
        receivable = self.partner.property_account_receivable_id
        equity = self.env["account.account"].search([
            ("account_type", "=", "equity_unaffected"), ("company_ids", "in", self.env.company.id),
        ], limit=1)
        journal = self.env["account.journal"].search([
            ("type", "=", "general"), ("company_id", "=", self.env.company.id),
        ], limit=1)
        opening = self.env["account.move"].create({
            "move_type": "entry",
            "journal_id": journal.id,
            "date": fields.Date.context_today(self.env.user),
            "line_ids": [
                Command.create({"account_id": receivable.id, "partner_id": self.partner.id, "debit": 1000.0}),
                Command.create({"account_id": receivable.id, "partner_id": other.id, "debit": 2500.0}),
                Command.create({"account_id": equity.id, "credit": 3500.0}),
            ],
        })
        opening.action_post()
        self.env.flush_all()

        report = self.env.ref("cc_textile_small_bills.small_bill_receivable_report")
        options = report.get_options({
            "date": {
                "date_from": False,
                "date_to": fields.Date.to_string(fields.Date.context_today(self.env.user)),
                "filter": "custom",
                "mode": "single",
            },
        })
        handler = self.env[report.custom_handler_model_name]
        by_partner = {row["grouping_key"]: row["total_due"]
                      for row in handler._get_small_bill_receivable_rows(report, options, "partner_id")}
        self.assertEqual(by_partner.get(self.partner.id), 1000.0)
        self.assertEqual(by_partner.get(other.id), 2500.0)

        # "Unfold all" batches entry rows per customer and must not fail.
        lines = report._get_lines({**options, "unfold_all": True})
        names = [line["name"] for line in lines]
        self.assertIn("Second Opening Customer", names)
        self.assertEqual(names.count(opening.name), 2, "the entry shows once under each customer")

    # ------------------------------------------------------------------
    # Regression: deductions, allocation order, implied group access
    # ------------------------------------------------------------------
    def test_register_payment_default_amount_counts_deductions(self):
        order = self._create_order()
        _bill, invoice = self._create_invoice_with_small_bill(order, billed_amount=360.0)
        small_invoice = invoice.cc_textile_small_invoice_ids
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": 100.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_discount").id, "amount": 40.0}),
            ],
        })
        action = small_invoice.action_register_payment()
        self.assertEqual(action["context"]["default_amount"], 100.0)

    def test_multi_invoice_wizard_allocates_oldest_first_net_of_deductions(self):
        old_order = self._create_order(qty=1.0)
        _bill, old_invoice = self._create_invoice_with_small_bill(old_order, billed_amount=180.0)
        new_order = self._create_order(qty=1.0)
        _bill, new_invoice = self._create_invoice_with_small_bill(new_order, billed_amount=180.0)
        for move, day in ((old_invoice, "2026-01-01"), (new_invoice, "2026-02-01")):
            move.invoice_date = day
            if "cc_textile_lr_no" in move._fields and not move.cc_textile_lr_no:
                move.cc_textile_lr_no = "TEST-LR"
            move.action_post()
        old_small = old_invoice.cc_textile_small_invoice_ids
        new_small = new_invoice.cc_textile_small_invoice_ids
        old_small.invoice_date = "2026-01-01"
        new_small.invoice_date = "2026-02-01"
        # 120 CH each; the old bill already got a 20 discount, so 100 is still due on it.
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": old_small.id,
            "amount": 0.0,
            "method": "other",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_discount").id, "amount": 20.0}),
            ],
        })
        action = (new_invoice | old_invoice).action_register_payment()
        wizard = self.env[action["res_model"]].with_context(action.get("context", {})).create({})
        wizard.cc_textile_is_small_bill_payment = True
        wizard._onchange_cc_textile_is_small_bill_payment()
        self.assertEqual(wizard.amount, 220.0)
        wizard.amount = 150.0
        wizard.action_create_payments()

        self.assertEqual(old_small.remaining_amount, 0.0)
        self.assertEqual(old_small.state, "done")
        self.assertEqual(new_small.paid_amount, 50.0)
        self.assertEqual(new_small.remaining_amount, 70.0)

    def test_small_bills_access_counts_implied_groups(self):
        self._set_small_bills_enabled(False)
        self.assertFalse(self.env["res.config.settings"]._cc_textile_small_bills_enabled())
        carrier = self.env["res.groups"].create({
            "name": "CH carrier group",
            "implied_ids": [Command.link(self.env.ref("cc_textile_small_bills.group_small_bills_enabled").id)],
        })
        self.env.user.write({"group_ids": [Command.link(carrier.id)]})
        # Implying re-adds the group to the user; drop the explicit link so only
        # the implied path is left.
        self.env.cr.execute(
            "DELETE FROM res_groups_users_rel WHERE gid = %s AND uid = %s",
            (self.env.ref("cc_textile_small_bills.group_small_bills_enabled").id, self.env.uid),
        )
        self.env.registry.clear_cache("groups")
        self.env.invalidate_all()
        self.assertTrue(self.env["res.config.settings"]._cc_textile_small_bills_enabled())

    def test_ch_invoices_menu_is_group_restricted(self):
        menu = self.env.ref("cc_textile_small_bills.menu_cc_textile_small_invoices")
        self.assertEqual(menu.group_ids, self.env.ref("cc_textile_small_bills.group_small_bills_enabled"))
        self.assertEqual(menu.action, self.env.ref("cc_textile_small_bills.action_small_invoices_menu"))
