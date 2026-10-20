from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "cc_textile_purchase_small_bills")
class TestPurchaseSmallBills(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env["res.partner"].create({
            "name": "CH Vendor",
            "supplier_rank": 1,
        })
        cls.purchase_user = new_test_user(
            cls.env,
            login="cc_purchase_small_bill_user",
            groups="purchase.group_purchase_user",
            name="Purchase Small Bill User",
        )
        cls.manager = new_test_user(
            cls.env,
            login="cc_purchase_small_bill_manager",
            groups="purchase.group_purchase_manager",
            name="Purchase Small Bill Manager",
        )
        group = cls.env.ref("cc_textile_purchase_small_bills.group_purchase_small_bills_enabled")
        group.write({
            "user_ids": [
                Command.link(cls.env.user.id),
                Command.link(cls.purchase_user.id),
                Command.link(cls.manager.id),
            ],
        })
        cls.env.registry.clear_cache("groups")
        cls.product = cls.env["product.product"].create({
            "name": "CH Purchase Product",
            "purchase_ok": True,
            "is_storable": True,
            "standard_price": 300.0,
            # Bill on ordered quantities so the vendor bill can be created before
            # the receipt is validated.
            "purchase_method": "purchase",
            "supplier_taxes_id": [Command.clear()],
        })

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _create_order(self, qty=2.0, price=300.0, full_cash=False, confirm=True):
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "user_id": self.purchase_user.id,
            "cc_textile_full_cash": full_cash,
            "order_line": [Command.create({
                "product_id": self.product.id,
                "product_qty": qty,
                "price_unit": price,
                "tax_ids": [Command.clear()],
            })],
        })
        if confirm:
            order.button_confirm()
        return order

    def _apply_small_bill_discount(self, order, percentage=40.0):
        order.cc_textile_small_bill_discount = percentage

    def _create_bill_with_small_bill(self, order, percentage=40.0):
        """Split the order and create the vendor bill; returns (register, bill, CH bill)."""
        self._apply_small_bill_discount(order, percentage=percentage)
        before = order.invoice_ids
        order.action_create_invoice()
        order.invalidate_recordset(["invoice_ids"])
        move = order.invoice_ids - before
        register = order.cc_textile_purchase_small_bill_ids.filtered(lambda row: row.state == "confirmed")[:1]
        return register, move, move.cc_textile_purchase_small_invoice_ids

    def _create_cash_bill(self, order, lr_no="LR-CASH-1"):
        action = order.action_cc_textile_create_cash_bill()
        wizard = self.env[action["res_model"]].with_context(action.get("context", {})).create({
            "lr_no": lr_no,
        })
        wizard.action_confirm()
        return order._cc_textile_standalone_small_invoices()

    def _deduction_type(self, xmlid):
        return self.env.ref(f"cc_textile_small_bills.{xmlid}")

    def _confirm_action_wizard(self, action, user=None):
        wizard = self.env[action["res_model"]].with_user(user or self.env.user).with_context(
            action.get("context", {})
        ).create({})
        return wizard.action_confirm()

    def _cancel_payment(self, payment):
        action = payment.with_user(self.manager).action_cancel()
        return self._confirm_action_wizard(action, user=self.manager)

    def _post_bill(self, move):
        move.invoice_date = move.invoice_date or fields.Date.context_today(self.env.user)
        move.action_post()
        return move

    # ------------------------------------------------------------------
    # Split (WT / CH) flow
    # ------------------------------------------------------------------
    def test_split_order_creates_register_and_ch_bill(self):
        order = self._create_order()
        register, move, ch_bill = self._create_bill_with_small_bill(order, percentage=40.0)

        self.assertTrue(register)
        self.assertTrue(register.name.startswith("PSB/"))
        self.assertEqual(register.total_amount, 240.0)
        self.assertEqual(register.purchase_order_id, order)

        self.assertEqual(len(ch_bill), 1)
        self.assertTrue(ch_bill.name.startswith("PSBI/"))
        self.assertEqual(ch_bill.total_amount, 240.0)
        self.assertEqual(ch_bill.partner_id, self.vendor)
        self.assertFalse(ch_bill.cc_textile_is_standalone)

        # The vendor bill only carries the booked (WT) part.
        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.amount_untaxed, 360.0)
        self.assertEqual(move.cc_textile_purchase_small_invoice_count, 1)
        self.assertEqual(move.cc_textile_purchase_small_invoice_ref, ch_bill.name)

    def test_ch_bill_lines_snapshot_the_split(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order, percentage=40.0)

        line = ch_bill.line_ids
        self.assertEqual(len(line), 1)
        self.assertEqual(line.product_id, self.product)
        self.assertEqual(line.billed_amount, 360.0)
        self.assertEqual(line.small_bill_amount, 240.0)
        self.assertEqual(line.discount, 40.0)

    def test_ch_bill_is_a_snapshot_and_cannot_be_edited(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)

        with self.assertRaises(UserError):
            ch_bill.write({"purchase_order_id": order.id})
        with self.assertRaises(UserError):
            ch_bill.line_ids.write({"small_bill_amount": 10.0})
        with self.assertRaises(UserError):
            self.env["cc.textile.purchase.small.invoice"].create({
                "purchase_order_id": order.id,
                "line_ids": [Command.create({"name": "x", "small_bill_amount": 1.0})],
            })

    def test_discount_cannot_change_after_vendor_bill(self):
        order = self._create_order()
        self._create_bill_with_small_bill(order)
        with self.assertRaises(UserError):
            order.cc_textile_small_bill_discount = 10.0

    # ------------------------------------------------------------------
    # Billing on received quantities
    # ------------------------------------------------------------------
    def _create_receive_order(self, qty=100.0, price=120.0):
        """A CH order whose product is billed on *received* quantities."""
        product = self.env["product.product"].create({
            "name": "CH Receive-billed Product",
            "purchase_ok": True,
            "is_storable": True,
            "purchase_method": "receive",
            "supplier_taxes_id": [Command.clear()],
        })
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_qty": qty,
                "price_unit": price,
                "tax_ids": [Command.clear()],
            })],
        })
        order.button_confirm()
        order.cc_textile_small_bill_discount = 50.0
        return order

    def _receive(self, order, qty):
        picking = order.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))[:1]
        for move in picking.move_ids:
            move.quantity = qty
            move.picked = True
        result = picking.button_validate()
        if isinstance(result, dict) and result.get("res_model") == "stock.backorder.confirmation":
            self.env[result["res_model"]].with_context(result["context"]).create({}).process()
        order.invalidate_recordset()

    def test_billing_before_receipt_is_blocked(self):
        """A zero-quantity bill would confirm the CH register (locking the split)
        against a zero vendor bill."""
        order = self._create_receive_order()
        with self.assertRaises(UserError):
            order.action_create_invoice()
        # Nothing was created and the split is still editable.
        self.assertFalse(order.cc_textile_purchase_small_bill_ids)
        self.assertFalse(order.invoice_ids)
        order.cc_textile_small_bill_discount = 60.0
        self.assertEqual(order.cc_textile_small_bill_discount, 60.0)

    def test_fully_billed_order_cannot_be_billed_again(self):
        order = self._create_receive_order()
        self._receive(order, 100.0)
        order.action_create_invoice()
        order.invalidate_recordset(["invoice_ids"])
        with self.assertRaises(UserError):
            order.action_create_invoice()

    def test_non_ch_order_billing_is_left_alone(self):
        """The guard must not change standard behaviour for orders without a split."""
        product = self.env["product.product"].create({
            "name": "Plain Receive-billed Product",
            "purchase_ok": True,
            "is_storable": True,
            "purchase_method": "receive",
            "supplier_taxes_id": [Command.clear()],
        })
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_qty": 10.0,
                "price_unit": 100.0,
                "tax_ids": [Command.clear()],
            })],
        })
        order.button_confirm()
        order.action_create_invoice()  # must not raise
        order.invalidate_recordset(["invoice_ids"])
        self.assertTrue(order.invoice_ids)

    def test_partial_billing_prorates_the_ch_amount(self):
        """Each vendor bill carries only its share of the line's CH amount, and the
        bills together add up to exactly the register total."""
        order = self._create_receive_order()  # 100 x 120 = 12,000 @ 50% CH

        self._receive(order, 40.0)
        before = order.invoice_ids
        order.action_create_invoice()
        order.invalidate_recordset(["invoice_ids"])
        bill1 = order.invoice_ids - before
        self.assertEqual(bill1.invoice_line_ids.quantity, 40.0)
        self.assertEqual(bill1.invoice_line_ids.discount, 50.0)
        self.assertEqual(bill1.amount_untaxed, 2400.0)
        self.assertEqual(bill1.invoice_line_ids.cc_textile_small_bill_amount, 2400.0)
        self.assertEqual(bill1.cc_textile_purchase_small_invoice_ids.total_amount, 2400.0)

        self._receive(order, 60.0)
        before = order.invoice_ids
        order.action_create_invoice()
        order.invalidate_recordset(["invoice_ids"])
        bill2 = order.invoice_ids - before
        self.assertEqual(bill2.invoice_line_ids.quantity, 60.0)
        self.assertEqual(bill2.amount_untaxed, 3600.0)
        self.assertEqual(bill2.invoice_line_ids.cc_textile_small_bill_amount, 3600.0)
        self.assertEqual(bill2.cc_textile_purchase_small_invoice_ids.total_amount, 3600.0)

        register = order.cc_textile_purchase_small_bill_ids.filtered(lambda b: b.state == "confirmed")
        ch_total = sum((bill1 | bill2).cc_textile_purchase_small_invoice_ids.mapped("total_amount"))
        self.assertEqual(len(register), 1, "the register is created once, for the whole order")
        self.assertEqual(ch_total, register.total_amount)
        self.assertEqual(ch_total + bill1.amount_untaxed + bill2.amount_untaxed, 12000.0)

    def test_second_billing_run_does_not_duplicate_the_ch_bill(self):
        order = self._create_order()
        _register, move, ch_bill = self._create_bill_with_small_bill(order)
        self._post_bill(move)
        # _post() re-runs the snapshot creation; it must stay idempotent.
        self.assertEqual(len(move.cc_textile_purchase_small_invoice_ids), 1)
        self.assertEqual(move.cc_textile_purchase_small_invoice_ids, ch_bill)

    # ------------------------------------------------------------------
    # Payments + deductions
    # ------------------------------------------------------------------
    def test_payment_with_deductions_settles_ch_bill(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)

        payment = self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": ch_bill.id,
            "amount": 200.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 30.0}),
                Command.create({"type_id": self._deduction_type("deduction_type_hamali").id, "amount": 10.0}),
            ],
        })

        self.assertEqual(payment.deduction_total, 40.0)
        self.assertEqual(payment.settled_amount, 240.0)
        self.assertEqual(ch_bill.paid_amount, 200.0)
        self.assertEqual(ch_bill.deduction_amount, 40.0)
        self.assertEqual(ch_bill.settled_amount, 240.0)
        self.assertEqual(ch_bill.remaining_amount, 0.0)
        self.assertEqual(ch_bill.payment_state, "paid")
        self.assertEqual(ch_bill.state, "done")

        self.assertEqual(len(ch_bill.deduction_ids), 2)
        self.assertEqual(sum(ch_bill.deduction_ids.mapped("amount")), 40.0)

    def test_pure_deduction_payment_closes_ch_bill(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)

        self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": ch_bill.id,
            "amount": 0.0,
            "method": "other",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_discount").id, "amount": 240.0}),
            ],
        })

        self.assertEqual(ch_bill.paid_amount, 0.0)
        self.assertEqual(ch_bill.deduction_amount, 240.0)
        self.assertEqual(ch_bill.remaining_amount, 0.0)
        self.assertEqual(ch_bill.payment_state, "paid")
        self.assertEqual(ch_bill.state, "done")

    def test_payment_plus_deductions_cannot_exceed_total(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)

        with self.assertRaises(ValidationError):
            self.env["cc.textile.purchase.small.invoice.payment"].create({
                "small_invoice_id": ch_bill.id,
                "amount": 240.0,
                "method": "cash",
                "deduction_ids": [
                    Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 40.0}),
                ],
            })

    def test_empty_payment_without_amount_or_deduction_is_blocked(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)

        with self.assertRaises(ValidationError):
            self.env["cc.textile.purchase.small.invoice.payment"].create({
                "small_invoice_id": ch_bill.id,
                "amount": 0.0,
                "method": "cash",
            })

    def test_deduction_amount_must_be_positive(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)

        with self.assertRaises(ValidationError):
            self.env["cc.textile.purchase.small.invoice.payment"].create({
                "small_invoice_id": ch_bill.id,
                "amount": 100.0,
                "method": "cash",
                "deduction_ids": [
                    Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": -5.0}),
                ],
            })

    def test_partial_payment_keeps_bill_confirmed(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)

        self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": ch_bill.id,
            "amount": 100.0,
            "method": "cash",
        })

        self.assertEqual(ch_bill.remaining_amount, 140.0)
        self.assertEqual(ch_bill.payment_state, "partial")
        self.assertEqual(ch_bill.state, "confirmed")

    def test_cancel_payment_with_deductions_reopens_ch_bill(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)
        payment = self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": ch_bill.id,
            "amount": 200.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 40.0}),
            ],
        })
        self.assertEqual(ch_bill.state, "done")

        self._cancel_payment(payment)

        self.assertEqual(payment.state, "cancelled")
        self.assertEqual(ch_bill.paid_amount, 0.0)
        self.assertEqual(ch_bill.deduction_amount, 0.0)
        self.assertEqual(ch_bill.remaining_amount, 240.0)
        self.assertEqual(ch_bill.payment_state, "not_paid")
        self.assertEqual(ch_bill.state, "confirmed")

    def test_payments_cannot_be_deleted(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)
        payment = self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": ch_bill.id,
            "amount": 100.0,
            "method": "cash",
        })
        with self.assertRaises(UserError):
            payment.unlink()

    def test_only_purchase_manager_can_cancel_a_payment(self):
        order = self._create_order()
        _register, _move, ch_bill = self._create_bill_with_small_bill(order)
        payment = self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": ch_bill.id,
            "amount": 100.0,
            "method": "cash",
        })
        with self.assertRaises(UserError):
            payment.with_user(self.purchase_user).action_cancel()

    # ------------------------------------------------------------------
    # Register Payment wizard
    # ------------------------------------------------------------------
    def test_register_payment_wizard_pays_the_ch_bill(self):
        order = self._create_order()
        _register, move, ch_bill = self._create_bill_with_small_bill(order)
        self._post_bill(move)

        action = move.action_register_payment()
        wizard = self.env[action["res_model"]].with_context(action.get("context", {})).create({})
        self.assertTrue(wizard.cc_textile_show_purchase_small_bill_payment)
        self.assertEqual(wizard.cc_textile_purchase_small_invoice_remaining_amount, 240.0)

        wizard.cc_textile_is_purchase_small_bill_payment = True
        wizard._onchange_cc_textile_is_purchase_small_bill_payment()
        self.assertEqual(wizard.amount, 240.0)
        # A CH payment books no journal entry, so the kasar section must be off.
        self.assertFalse(wizard.cc_discount_available)

        payments_before = self.env["account.payment"].search_count([])
        wizard.action_create_payments()

        self.assertEqual(ch_bill.paid_amount, 240.0)
        self.assertEqual(ch_bill.payment_state, "paid")
        # No accounting payment was created for the CH side.
        self.assertEqual(self.env["account.payment"].search_count([]), payments_before)

    def test_register_payment_wizard_cannot_overpay_the_ch_bill(self):
        order = self._create_order()
        _register, move, _ch_bill = self._create_bill_with_small_bill(order)
        self._post_bill(move)

        action = move.action_register_payment()
        wizard = self.env[action["res_model"]].with_context(action.get("context", {})).create({})
        wizard.cc_textile_is_purchase_small_bill_payment = True
        wizard.amount = 500.0
        with self.assertRaises(UserError):
            wizard.action_create_payments()

    # ------------------------------------------------------------------
    # Full cash (CHP) purchase orders
    # ------------------------------------------------------------------
    def test_full_cash_order_uses_chp_sequence_and_full_discount(self):
        order = self._create_order(full_cash=True, confirm=False)
        self.assertTrue(order.name.startswith("CHP/"))
        self.assertEqual(order.cc_textile_small_bill_discount, 100.0)
        self.assertEqual(order.order_line.discount, 100.0)
        self.assertEqual(order.amount_total, 0.0)

    def test_full_cash_flag_swaps_and_restores_sequence(self):
        order = self._create_order(confirm=False)
        regular_name = order.name
        self.assertFalse(regular_name.startswith("CHP/"))

        order.cc_textile_full_cash = True
        self.assertTrue(order.name.startswith("CHP/"))
        self.assertEqual(order.cc_textile_regular_name, regular_name)
        self.assertEqual(order.cc_textile_small_bill_discount, 100.0)

        order.cc_textile_full_cash = False
        self.assertEqual(order.name, regular_name)
        self.assertFalse(order.cc_textile_regular_name)
        self.assertEqual(order.cc_textile_small_bill_discount, 0.0)

    def test_full_cash_order_never_gets_a_vendor_bill(self):
        order = self._create_order(full_cash=True)
        self.assertEqual(order.invoice_status, "no")
        with self.assertRaises(UserError):
            order.action_create_invoice()

    def test_full_cash_bill_creates_register_cash_bill_and_receives(self):
        order = self._create_order(full_cash=True)
        receipt = order.picking_ids
        self.assertEqual(len(receipt), 1)
        self.assertNotEqual(receipt.state, "done")

        cash_bill = self._create_cash_bill(order)

        self.assertEqual(len(cash_bill), 1)
        self.assertTrue(cash_bill.cc_textile_is_standalone)
        self.assertFalse(cash_bill.account_move_id)
        self.assertEqual(cash_bill.total_amount, 600.0)
        self.assertEqual(cash_bill.cc_textile_lr_no, "LR-CASH-1")
        self.assertFalse(order.invoice_ids)

        register = order.cc_textile_purchase_small_bill_ids.filtered(lambda b: b.state == "confirmed")
        self.assertEqual(len(register), 1)
        self.assertEqual(register.total_amount, 600.0)

        # Creating the cash bill validated the receipt: the goods came in.
        self.assertEqual(receipt.state, "done")

    def test_full_cash_bill_cannot_be_issued_twice(self):
        order = self._create_order(full_cash=True)
        self._create_cash_bill(order)
        with self.assertRaises(UserError):
            self._create_cash_bill(order, lr_no="LR-CASH-2")

    def test_full_cash_bill_payment_settles_like_ch(self):
        order = self._create_order(full_cash=True)
        cash_bill = self._create_cash_bill(order)

        self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": cash_bill.id,
            "amount": 550.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_hamali").id, "amount": 50.0}),
            ],
        })

        self.assertEqual(cash_bill.settled_amount, 600.0)
        self.assertEqual(cash_bill.payment_state, "paid")
        self.assertEqual(cash_bill.state, "done")

    def test_cancelling_the_register_cancels_the_cash_bill(self):
        order = self._create_order(full_cash=True)
        cash_bill = self._create_cash_bill(order)
        register = order.cc_textile_purchase_small_bill_ids.filtered(lambda b: b.state == "confirmed")

        action = register.with_user(self.manager).action_cancel()
        self._confirm_action_wizard(action, user=self.manager)

        self.assertEqual(register.state, "cancelled")
        self.assertEqual(cash_bill.state, "cancelled")

    def test_cannot_cancel_register_while_a_cash_payment_is_active(self):
        order = self._create_order(full_cash=True)
        cash_bill = self._create_cash_bill(order)
        self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": cash_bill.id,
            "amount": 100.0,
            "method": "cash",
        })
        register = order.cc_textile_purchase_small_bill_ids.filtered(lambda b: b.state == "confirmed")
        with self.assertRaises(UserError):
            register.with_user(self.manager)._action_cancel_confirmed()

    def test_full_cash_flag_locked_after_cash_bill(self):
        order = self._create_order(full_cash=True)
        self._create_cash_bill(order)
        with self.assertRaises(UserError):
            order.cc_textile_full_cash = False

    # ------------------------------------------------------------------
    # CH Payable report
    # ------------------------------------------------------------------
    def test_ch_payable_report_counts_deductions_as_settled(self):
        order = self._create_order()
        _register, move, ch_bill = self._create_bill_with_small_bill(order)
        self._post_bill(move)

        report = self.env.ref("cc_textile_purchase_small_bills.purchase_small_bill_payable_report")
        options = report.get_options({
            "date": {
                "date_from": False,
                "date_to": fields.Date.to_string(fields.Date.context_today(self.env.user)),
                "filter": "custom",
                "mode": "single",
            },
        })
        handler = self.env[report.custom_handler_model_name]
        rows = handler._get_purchase_small_bill_payable_rows(report, options, "move_id")
        bill_rows = [row for row in rows if row["grouping_key"] == move.id]
        self.assertEqual(len(bill_rows), 1)
        # WT due is the posted vendor bill; CH due is the small bill.
        self.assertEqual(bill_rows[0]["small_bill_due"], 240.0)
        self.assertEqual(bill_rows[0]["original_due"], 360.0)
        self.assertEqual(bill_rows[0]["untaxed_amount"], 360.0)

        # Settle the CH side with cash + a deduction; only the WT part remains.
        self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": ch_bill.id,
            "amount": 200.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_aadat").id, "amount": 40.0}),
            ],
        })
        rows = handler._get_purchase_small_bill_payable_rows(report, options, "move_id")
        bill_rows = [row for row in rows if row["grouping_key"] == move.id]
        self.assertEqual(len(bill_rows), 1)
        self.assertEqual(bill_rows[0]["small_bill_due"], 0.0)
        self.assertEqual(bill_rows[0]["original_due"], 360.0)

    def test_ch_payable_report_shows_standalone_cash_bills(self):
        order = self._create_order(full_cash=True)
        cash_bill = self._create_cash_bill(order)

        report = self.env.ref("cc_textile_purchase_small_bills.purchase_small_bill_payable_report")
        options = report.get_options({
            "date": {
                "date_from": False,
                "date_to": fields.Date.to_string(fields.Date.context_today(self.env.user)),
                "filter": "custom",
                "mode": "single",
            },
        })
        handler = self.env[report.custom_handler_model_name]
        rows = handler._get_purchase_small_bill_payable_rows(report, options, "partner_id")
        vendor_rows = [row for row in rows if row["grouping_key"] == self.vendor.id]
        self.assertTrue(vendor_rows)
        self.assertEqual(sum(row["small_bill_due"] for row in vendor_rows), cash_bill.total_amount)

    # ------------------------------------------------------------------
    # Vendor statement
    # ------------------------------------------------------------------
    def test_vendor_statement_lists_outstanding_ch_bills(self):
        order = self._create_order()
        _register, move, ch_bill = self._create_bill_with_small_bill(order)
        self._post_bill(move)

        self.assertEqual(self.vendor.cc_textile_purchase_small_bill_due_count, 1)
        self.assertEqual(self.vendor.cc_textile_purchase_small_bill_due_total, 240.0)
        self.assertIn(ch_bill, self.vendor._cc_textile_outstanding_purchase_small_invoices())
        self.assertIn(move, self.vendor._cc_textile_vendor_statement_open_bills())

        found = self.env["res.partner"].search([("cc_textile_purchase_small_bill_due_count", ">", 0)])
        self.assertIn(self.vendor, found)

    def test_vendor_with_only_normal_bills_can_still_get_a_statement(self):
        """The CH group gates the CH *section*, not the statement itself."""
        order = self._create_order()
        move = order.invoice_ids
        order.action_create_invoice()
        order.invalidate_recordset(["invoice_ids"])
        move = order.invoice_ids - move
        self._post_bill(move)
        self.vendor.invalidate_recordset()

        self.assertEqual(self.vendor.cc_textile_purchase_small_bill_due_count, 0)
        self.assertTrue(self.vendor.cc_textile_has_vendor_statement_due)

        action = self.vendor.action_cc_textile_send_vendor_statement()
        wizard = self.env[action["res_model"]].with_context(action["context"]).create({})
        self.assertTrue(wizard.include_invoices)
        self.assertFalse(wizard.include_small_bills)
        self.assertEqual(
            wizard._get_report_data(),
            {"include_bills": True, "include_small_bills": False},
        )

    def test_ch_section_is_refused_to_a_user_without_the_group(self):
        """Ticking the CH box (or forging the context) must not leak the CH section."""
        order = self._create_order()
        _register, move, _ch = self._create_bill_with_small_bill(order)
        self._post_bill(move)

        group = self.env.ref("cc_textile_purchase_small_bills.group_purchase_small_bills_enabled")
        users = self.env.user | self.purchase_user | self.manager
        self.env.cr.execute(
            "DELETE FROM res_groups_users_rel WHERE gid = %s AND uid = ANY(%s)",
            (group.id, users.ids),
        )
        self.env.registry.clear_cache("groups")
        self.env.invalidate_all()
        try:
            wizard = self.env["cc.textile.purchase.small.bill.statement.wizard"].create({
                "partner_id": self.vendor.id,
                "include_invoices": True,
                "include_small_bills": True,
            })
            self.assertFalse(wizard._get_report_data()["include_small_bills"])

            report_model = self.env["report.cc_textile_purchase_small_bills.report_vendor_statement"]
            values = report_model.with_context(
                cc_stmt_include_vendor_bills=True,
                cc_stmt_include_purchase_small_bills=True,
            )._get_report_values(self.vendor.ids)
            self.assertFalse(values["include_small_bills"])
            self.assertTrue(values["include_bills"])
        finally:
            group.write({"user_ids": [Command.link(user.id) for user in users]})
            self.env.registry.clear_cache("groups")
            self.env.invalidate_all()

    def test_vendor_statement_report_values_respect_scope(self):
        order = self._create_order()
        _register, move, _ch_bill = self._create_bill_with_small_bill(order)
        self._post_bill(move)

        report_model = self.env["report.cc_textile_purchase_small_bills.report_vendor_statement"]
        values = report_model.with_context(
            cc_stmt_include_vendor_bills=False,
            cc_stmt_include_purchase_small_bills=True,
        )._get_report_values(self.vendor.ids)
        self.assertFalse(values["include_bills"])
        self.assertTrue(values["include_small_bills"])

    # ------------------------------------------------------------------
    # Access gate
    # ------------------------------------------------------------------
    def test_ch_features_require_the_group(self):
        group = self.env.ref("cc_textile_purchase_small_bills.group_purchase_small_bills_enabled")
        users = self.env.user | self.purchase_user | self.manager
        self.env.cr.execute(
            "DELETE FROM res_groups_users_rel WHERE gid = %s AND uid = ANY(%s)",
            (group.id, users.ids),
        )
        self.env.registry.clear_cache("groups")
        self.env.invalidate_all()
        try:
            order = self._create_order()
            with self.assertRaises(UserError):
                order.cc_textile_small_bill_discount = 40.0
        finally:
            group.write({"user_ids": [Command.link(user.id) for user in users]})
            self.env.registry.clear_cache("groups")
            self.env.invalidate_all()


    # ------------------------------------------------------------------
    # Regression: per-vendor grouping, deductions, kasar in CH mode
    # ------------------------------------------------------------------
    def test_ch_payable_report_keeps_cash_bills_of_vendors_apart(self):
        other_vendor = self.env["res.partner"].create({"name": "Second CH Vendor", "supplier_rank": 1})
        order_a = self._create_order(full_cash=True)
        bill_a = self._create_cash_bill(order_a, lr_no="LR-A")
        order_b = self._create_order(full_cash=True, confirm=False)
        order_b.partner_id = other_vendor
        order_b.button_confirm()
        bill_b = self._create_cash_bill(order_b, lr_no="LR-B")

        report = self.env.ref("cc_textile_purchase_small_bills.purchase_small_bill_payable_report")
        options = report.get_options({
            "date": {
                "date_from": False,
                "date_to": fields.Date.to_string(fields.Date.context_today(self.env.user)),
                "filter": "custom",
                "mode": "single",
            },
        })
        handler = self.env[report.custom_handler_model_name]
        rows = handler._get_purchase_small_bill_payable_rows(report, options, "partner_id")
        due = {row["grouping_key"]: row["small_bill_due"] for row in rows}
        self.assertEqual(due.get(self.vendor.id), bill_a.total_amount)
        self.assertEqual(due.get(other_vendor.id), bill_b.total_amount)

        rows = handler._get_purchase_small_bill_payable_rows(report, options, "move_id")
        cash_rows = [row for row in rows if not row["grouping_key"]]
        self.assertEqual({row["partner_id"] for row in cash_rows} >= {self.vendor.id, other_vendor.id}, True)

    def test_register_payment_default_amount_counts_deductions(self):
        order = self._create_order()
        _register, move, ch_bill = self._create_bill_with_small_bill(order)
        self._post_bill(move)
        self.env["cc.textile.purchase.small.invoice.payment"].create({
            "small_invoice_id": ch_bill.id,
            "amount": 100.0,
            "method": "cash",
            "deduction_ids": [
                Command.create({"type_id": self._deduction_type("deduction_type_discount").id, "amount": 40.0}),
            ],
        })
        action = ch_bill.action_register_payment()
        self.assertEqual(action["context"]["default_amount"], 100.0)


@tagged("post_install", "-at_install", "cc_textile_purchase_small_bills")
class TestVendorPaymentDiscount(TransactionCase):
    """The Discount / Kasar section of the Register Payment wizard, vendor side."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env["res.partner"].create({
            "name": "Kasar Vendor",
            "supplier_rank": 1,
        })
        cls.company = cls.env.company

    def _create_vendor_bill(self, amount=1000.0):
        move = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.vendor.id,
            "invoice_date": fields.Date.context_today(self.env.user),
            "invoice_line_ids": [Command.create({
                "name": "Kasar test line",
                "quantity": 1.0,
                "price_unit": amount,
                "tax_ids": [Command.clear()],
            })],
        })
        move.action_post()
        return move

    def _wizard(self, move):
        action = move.action_register_payment()
        return self.env[action["res_model"]].with_context(action.get("context", {})).create({})

    def _discount_lines(self, discount_account, partner):
        """The kasar journal items. Looked up by account rather than by move ref:
        an Odoo 19 payment posts its own move_type='entry' move too."""
        return self.env["account.move.line"].search([
            ("account_id", "=", discount_account.id),
            ("partner_id", "=", partner.commercial_partner_id.id),
            ("move_id.move_type", "=", "entry"),
            ("parent_state", "=", "posted"),
        ])

    def test_discount_section_is_available_on_a_vendor_bill(self):
        move = self._create_vendor_bill()
        wizard = self._wizard(move)
        self.assertTrue(wizard.cc_discount_available)
        self.assertTrue(wizard.cc_discount_is_vendor)

    def test_vendor_kasar_books_dr_payable_cr_income_and_settles_the_bill(self):
        move = self._create_vendor_bill(amount=1000.0)
        wizard = self._wizard(move)
        wizard.cc_discount_amount = 100.0
        wizard._onchange_cc_discount_amount()
        self.assertEqual(wizard.amount, 900.0)
        # Cash + discount exactly settle the bill, so no write-off is offered.
        self.assertEqual(wizard.payment_difference, 0.0)

        wizard.action_create_payments()

        discount_account = self.company._cc_textile_get_discount_account(is_vendor=True)
        self.assertEqual(discount_account.account_type, "income_other")

        discount_line = self._discount_lines(discount_account, self.vendor)
        self.assertEqual(len(discount_line), 1, "the kasar journal entry was not created")
        entry = discount_line.move_id
        self.assertEqual(entry.state, "posted")
        self.assertIn(move.name, entry.ref)

        payable_line = entry.line_ids.filtered(
            lambda line: line.account_id.account_type == "liability_payable"
        )
        self.assertEqual(discount_line.credit, 100.0)
        self.assertEqual(discount_line.debit, 0.0)
        self.assertEqual(payable_line.debit, 100.0)
        self.assertEqual(payable_line.credit, 0.0)
        self.assertEqual(payable_line.partner_id, self.vendor)
        self.assertTrue(payable_line.reconciled)

        self.assertEqual(move.amount_residual, 0.0)
        # 'in_payment' when the journal uses an outstanding account, 'paid' otherwise.
        self.assertIn(move.payment_state, ("paid", "in_payment"))

    def test_vendor_kasar_cannot_cover_the_whole_bill(self):
        move = self._create_vendor_bill(amount=1000.0)
        wizard = self._wizard(move)
        wizard.cc_discount_amount = 1000.0
        wizard.amount = 0.0
        with self.assertRaises(UserError):
            wizard.action_create_payments()

    def test_customer_discount_still_debits_the_expense_account(self):
        customer = self.env["res.partner"].create({"name": "Kasar Customer", "customer_rank": 1})
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": customer.id,
            "invoice_date": fields.Date.context_today(self.env.user),
            "invoice_line_ids": [Command.create({
                "name": "Kasar test line",
                "quantity": 1.0,
                "price_unit": 1000.0,
                "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()
        wizard = self._wizard(invoice)
        self.assertTrue(wizard.cc_discount_available)
        self.assertFalse(wizard.cc_discount_is_vendor)

        wizard.cc_discount_amount = 100.0
        wizard._onchange_cc_discount_amount()
        wizard.action_create_payments()

        discount_account = self.company._cc_textile_get_discount_account(is_vendor=False)
        discount_line = self._discount_lines(discount_account, customer)
        self.assertEqual(len(discount_line), 1)
        self.assertIn(invoice.name, discount_line.move_id.ref)
        self.assertEqual(discount_line.debit, 100.0)
        self.assertEqual(discount_line.credit, 0.0)
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def test_kasar_hidden_in_sales_ch_mode(self):
        customer = self.env["res.partner"].create({"name": "Kasar CH Customer", "customer_rank": 1})
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": customer.id,
            "invoice_date": fields.Date.context_today(self.env.user),
            "invoice_line_ids": [Command.create({
                "name": "Kasar CH line",
                "quantity": 1.0,
                "price_unit": 500.0,
                "tax_ids": [Command.clear()],
            })],
        })
        invoice.action_post()
        wizard = self._wizard(invoice)
        self.assertTrue(wizard.cc_discount_available)
        wizard.cc_textile_is_small_bill_payment = True
        self.assertFalse(wizard.cc_discount_available)
