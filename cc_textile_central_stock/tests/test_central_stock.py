from odoo import Command
from odoo.exceptions import UserError
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import Form, new_test_user, tagged


@tagged("post_install", "-at_install", "cc_textile_central_stock")
class TestCentralStock(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.central_company = cls.company_data["company"]
        branch_data = cls.setup_other_company(name="Central Stock Branch")
        cls.branch_company = branch_data["company"]

        cls.env.user.write({
            "company_ids": [
                Command.link(cls.central_company.id),
                Command.link(cls.branch_company.id),
            ],
            "group_ids": [
                Command.link(cls.env.ref("sales_team.group_sale_manager").id),
            ],
        })

        cls.central_warehouse = cls._ensure_warehouse(cls.central_company, "CEN")
        cls.branch_warehouse = cls._ensure_warehouse(cls.branch_company, "BRN")

        cls._set_central_param(cls.central_warehouse.id)

        cls.customer = cls.env["res.partner"].create({
            "name": "Central Stock Customer",
        })

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @classmethod
    def _ensure_warehouse(cls, company, code):
        warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", company.id)], limit=1
        )
        if not warehouse:
            warehouse = cls.env["stock.warehouse"].with_company(company).create({
                "name": "%s Warehouse" % company.name,
                "code": code,
                "company_id": company.id,
            })
        return warehouse

    @classmethod
    def _set_central_param(cls, warehouse_id):
        cls.env["ir.config_parameter"].sudo().set_param(
            "cc_textile_central_stock.central_warehouse_id",
            warehouse_id or "",
        )

    @classmethod
    def _product(cls, name="Central Product", price=100.0, storable=True):
        return cls.env["product.product"].create({
            "name": name,
            "sale_ok": True,
            "is_storable": storable,
            "type": "consu" if storable else "service",
            "invoice_policy": "order",
            "categ_id": cls.product_category.id,
            "taxes_id": [Command.clear()],
            "lst_price": price,
        })

    @classmethod
    def _seed_stock(cls, product, qty):
        cls.env["stock.quant"]._update_available_quantity(
            product, cls.central_warehouse.lot_stock_id, qty,
        )

    def _branch_order(self, lines):
        """lines = list of (product, qty)."""
        return self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "company_id": self.branch_company.id,
            "order_line": [
                Command.create({
                    "product_id": product.id,
                    "product_uom_qty": qty,
                    "tax_ids": [Command.clear()],
                })
                for product, qty in lines
            ],
        })

    def _central_pickings(self, order):
        return order.picking_ids.filtered(
            lambda p: p.picking_type_code == "outgoing"
            and p.company_id == self.central_company
            and p.state != "cancel"
        )

    def _branch_pickings(self, order):
        return order.picking_ids.filtered(
            lambda p: p.company_id == self.branch_company and p.state != "cancel"
        )

    @staticmethod
    def _post_with_lr(invoice, lr="LR-CEN-001"):
        invoice.cc_textile_lr_no = lr
        invoice.action_post()

    # ------------------------------------------------------------------
    # Reserve-on-create + live sync
    # ------------------------------------------------------------------
    def test_reserve_on_create_from_central(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 3.0)])

        self.assertEqual(order.company_id, self.branch_company)
        self.assertEqual(order.state, "draft")
        pickings = self._central_pickings(order)
        self.assertEqual(len(pickings), 1)
        self.assertEqual(pickings.company_id, self.central_company)
        self.assertEqual(pickings.location_id, self.central_warehouse.lot_stock_id)
        self.assertEqual(pickings.state, "assigned")
        self.assertEqual(pickings.move_ids.product_uom_qty, 3.0)
        self.assertEqual(
            order.cc_textile_order_now_stock_warehouse_id, self.central_warehouse
        )
        self.assertEqual(
            order.cc_textile_order_now_stock_company_id, self.central_company
        )

    def test_live_resync_add_line(self):
        product_a = self._product("A")
        product_b = self._product("B")
        self._seed_stock(product_a, 10.0)
        self._seed_stock(product_b, 10.0)
        order = self._branch_order([(product_a, 2.0)])

        order.write({
            "order_line": [Command.create({
                "product_id": product_b.id,
                "product_uom_qty": 4.0,
                "tax_ids": [Command.clear()],
            })],
        })

        pickings = self._central_pickings(order)
        self.assertEqual(len(pickings), 1)
        moves = pickings.move_ids
        self.assertEqual(set(moves.mapped("product_id")), {product_a, product_b})
        self.assertEqual(moves.filtered(lambda m: m.product_id == product_b).product_uom_qty, 4.0)
        self.assertEqual(pickings.state, "assigned")

    def test_live_resync_change_qty(self):
        product = self._product()
        self._seed_stock(product, 20.0)
        order = self._branch_order([(product, 2.0)])
        move = self._central_pickings(order).move_ids
        self.assertEqual(move.product_uom_qty, 2.0)

        order.order_line.product_uom_qty = 7.0

        pickings = self._central_pickings(order)
        self.assertEqual(len(pickings.move_ids), 1)
        self.assertEqual(pickings.move_ids.product_uom_qty, 7.0)
        self.assertEqual(pickings.state, "assigned")

    def test_live_resync_remove_line(self):
        product_a = self._product("A")
        product_b = self._product("B")
        self._seed_stock(product_a, 10.0)
        self._seed_stock(product_b, 10.0)
        order = self._branch_order([(product_a, 2.0), (product_b, 3.0)])
        self.assertEqual(len(self._central_pickings(order).move_ids), 2)

        line_b = order.order_line.filtered(lambda sol: sol.product_id == product_b)
        order.write({"order_line": [Command.delete(line_b.id)]})

        live_moves = self._central_pickings(order).move_ids.filtered(
            lambda m: m.state != "cancel"
        )
        self.assertEqual(live_moves.product_id, product_a)
        self.assertEqual(live_moves.product_uom_qty, 2.0)

    def test_company_switch_central_to_branch_reserves(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        # Created in the central company -> no central reservation initially.
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "company_id": self.central_company.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": 2.0,
                "tax_ids": [Command.clear()],
            })],
        })
        self.assertFalse(self._central_pickings(order))

        order.company_id = self.branch_company
        pickings = self._central_pickings(order)
        self.assertEqual(len(pickings), 1)
        self.assertEqual(pickings.company_id, self.central_company)

    def test_company_switch_branch_to_central_tears_down(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 2.0)])
        self.assertEqual(len(self._central_pickings(order)), 1)

        order.company_id = self.central_company
        self.assertFalse(self._central_pickings(order))
        self.assertFalse(order.cc_textile_order_now_stock_warehouse_id)
        self.assertFalse(order.cc_textile_order_now_stock_company_id)

    # ------------------------------------------------------------------
    # Confirm / invoice / delivery
    # ------------------------------------------------------------------
    def test_confirm_creates_no_branch_picking(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 2.0)])

        order.action_confirm()

        self.assertEqual(order.state, "sale")
        self.assertEqual(len(self._central_pickings(order)), 1)
        self.assertEqual(self._central_pickings(order).company_id, self.central_company)
        self.assertFalse(self._branch_pickings(order))

    def test_warehouse_stays_on_branch_and_confirm_passes(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 2.0)])

        self.assertEqual(order.warehouse_id.company_id, self.branch_company)
        # Must not raise the _check_warehouse constraint.
        order.action_confirm()
        self.assertEqual(order.state, "sale")

    def test_invoice_posts_in_branch_and_validates_central_delivery(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 4.0)])
        order.action_confirm()
        picking = self._central_pickings(order)
        self.assertEqual(picking.state, "assigned")

        invoice = order._create_invoices()
        self.assertEqual(invoice.company_id, self.branch_company)
        self._post_with_lr(invoice)

        self.assertEqual(invoice.state, "posted")
        self.assertEqual(picking.state, "done")
        self.assertEqual(picking.company_id, self.central_company)
        self.assertEqual(picking.move_ids.quantity, 4.0)
        self.assertEqual(order.order_line.qty_delivered, 4.0)

    def test_short_stock_blocks_invoice_creation(self):
        product = self._product()
        self._seed_stock(product, 1.0)  # only 1 available, order 5
        order = self._branch_order([(product, 5.0)])
        order.action_confirm()

        # The central delivery can only reserve 1 of 5 -> invoicing is blocked.
        with self.assertRaises(UserError):
            order._create_invoices()

    def test_short_stock_blocks_invoice_post_when_reservation_lost(self):
        product = self._product()
        self._seed_stock(product, 5.0)
        order = self._branch_order([(product, 5.0)])
        order.action_confirm()
        invoice = order._create_invoices()  # fully reserved -> allowed

        # Stock disappears after the invoice is created: unreserve + remove it.
        picking = self._central_pickings(order)
        picking.move_ids.sudo()._do_unreserve()
        self._seed_stock(product, -5.0)

        invoice.cc_textile_lr_no = "LR-CEN-SHORT"
        with self.assertRaises(UserError):
            invoice.action_post()

    def test_short_stock_allows_invoice_once_restocked(self):
        product = self._product()
        self._seed_stock(product, 1.0)
        order = self._branch_order([(product, 5.0)])
        order.action_confirm()
        with self.assertRaises(UserError):
            order._create_invoices()

        # Top up the central warehouse -> reservation completes -> invoice allowed.
        self._seed_stock(product, 4.0)
        invoice = order._create_invoices()
        self.assertEqual(invoice.company_id, self.branch_company)
        self._post_with_lr(invoice)
        self.assertEqual(self._central_pickings(order).state, "done")

    def test_service_only_order_has_no_picking(self):
        service = self._product("Service", storable=False)
        order = self._branch_order([(service, 2.0)])

        self.assertFalse(self._central_pickings(order))
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()  # no delivery => LR No not required
        self.assertEqual(invoice.state, "posted")
        self.assertFalse(self._branch_pickings(order))

    def test_downpayment_invoice_does_not_validate_delivery(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 4.0)])
        order.action_confirm()
        picking = self._central_pickings(order)

        downpayment = self.env["sale.advance.payment.inv"].with_context(
            active_model="sale.order", active_ids=order.ids
        ).create({
            "advance_payment_method": "fixed",
            "fixed_amount": 10.0,
        })
        downpayment.create_invoices()
        dp_invoice = order.invoice_ids
        dp_invoice.action_post()  # down-payment only => no delivery to validate
        self.assertEqual(dp_invoice.state, "posted")
        self.assertEqual(picking.state, "assigned")

        final_invoice = order._create_invoices(final=True)
        self._post_with_lr(final_invoice, lr="LR-CEN-002")
        self.assertEqual(picking.state, "done")

    def test_unconfigured_central_is_inert(self):
        self._set_central_param(False)
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 2.0)])

        # No central reservation; behaves like a normal branch-company order.
        self.assertFalse(self._central_pickings(order))
        order.action_confirm()
        self.assertTrue(self._branch_pickings(order))
        # restore for any later assertions in this method
        self._set_central_param(self.central_warehouse.id)

    def test_salesperson_without_central_company(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        restricted = new_test_user(
            self.env,
            login="cc_textile_central_branch_seller",
            groups="sales_team.group_sale_salesman,stock.group_stock_user",
            name="Branch Seller",
            company_id=self.branch_company.id,
        )
        restricted.write({"company_ids": [Command.set(self.branch_company.ids)]})

        order = self.env["sale.order"].with_user(restricted).create({
            "partner_id": self.customer.id,
            "company_id": self.branch_company.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": 2.0,
                "tax_ids": [Command.clear()],
            })],
        })
        pickings = self._central_pickings(order)
        self.assertEqual(len(pickings), 1)
        self.assertEqual(pickings.company_id, self.central_company)
        self.assertEqual(pickings.state, "assigned")

        order.with_user(restricted).action_confirm()
        self.assertEqual(order.state, "sale")
        self.assertFalse(self._branch_pickings(order))

    def test_no_approval_flag_is_set(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 2.0)])
        self.assertFalse(order.cc_textile_order_now_requires_approval)
        self.assertFalse(order.cc_textile_order_now_approval_state)
        # Delivery validation is not blocked by the website approval gate.
        order.action_confirm()
        invoice = order._create_invoices()
        self._post_with_lr(invoice)
        self.assertEqual(self._central_pickings(order).state, "done")

    # ------------------------------------------------------------------
    # On Hand / Free Qty order-line columns
    # ------------------------------------------------------------------
    def test_line_shows_central_warehouse_qty(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 3.0)])
        line = order.order_line

        self.env.invalidate_all()
        # On Hand = physical stock at the central warehouse.
        self.assertEqual(line.cc_textile_line_on_hand, 10.0)
        # Free Qty is net of this order's own central reservation (3 of 10).
        self.assertEqual(line.cc_textile_line_free_qty, 7.0)

    def test_line_qty_shows_before_the_order_is_saved(self):
        """Picking a product must fill the columns straight away: users set the
        quantity from them, so waiting for the save (which is what assigns the
        central warehouse) showed an empty/branch stock figure."""
        product = self._product()
        self._seed_stock(product, 10.0)

        form = Form(self.env["sale.order"].with_company(self.branch_company))
        form.partner_id = self.customer
        with form.order_line.new() as line:
            line.product_id = product
            line.product_uom_qty = 3.0
            self.assertEqual(line.cc_textile_line_on_hand, 10.0)
            self.assertEqual(line.cc_textile_line_free_qty, 10.0)

        order = form.save()
        self.assertEqual(order.company_id, self.branch_company)
        # A line added to an already-saved order resolves the same way.
        form = Form(order)
        with form.order_line.new() as line:
            line.product_id = product
            line.product_uom_qty = 1.0
            self.assertEqual(line.cc_textile_line_on_hand, 10.0)

    def test_line_qty_reads_own_warehouse_for_main_order(self):
        product = self._product()
        self._seed_stock(product, 8.0)
        order = self.env["sale.order"].create({
            "partner_id": self.customer.id,
            "company_id": self.central_company.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": 2.0,
                "tax_ids": [Command.clear()],
            })],
        })
        line = order.order_line

        self.env.invalidate_all()
        # Main-company order: no central decoupling, reads its own warehouse
        # (which is the central/main warehouse), nothing reserved while draft.
        self.assertEqual(line.cc_textile_line_on_hand, 8.0)
        self.assertEqual(line.cc_textile_line_free_qty, 8.0)

    def test_service_line_qty_is_zero(self):
        service = self._product("Service", storable=False)
        order = self._branch_order([(service, 2.0)])
        line = order.order_line

        self.env.invalidate_all()
        self.assertEqual(line.cc_textile_line_on_hand, 0.0)
        self.assertEqual(line.cc_textile_line_free_qty, 0.0)

    # ------------------------------------------------------------------
    # Line removal must release the reservation (no orphaned pickings)
    # ------------------------------------------------------------------
    def _order_pickings_by_origin(self, order):
        """All non-cancelled pickings carrying this order's origin, including
        ones that detached from the order (sale_id lost)."""
        return self.env["stock.picking"].sudo().search([
            ("origin", "=", order.name),
            ("state", "not in", ("done", "cancel")),
        ])

    def _central_free_qty(self, product):
        self.env.invalidate_all()
        return product.with_context(warehouse_id=self.central_warehouse.id).free_qty

    def test_remove_all_lines_releases_reservation(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 3.0)])
        self.assertEqual(self._central_free_qty(product), 7.0)

        order.write({"order_line": [Command.delete(order.order_line.id)]})

        self.assertFalse(self._order_pickings_by_origin(order))
        self.assertEqual(self._central_free_qty(product), 10.0)

        # Re-adding a line must yield exactly one live picking and a single
        # reservation — not a stale one plus a new one.
        order.write({
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": 3.0,
                "tax_ids": [Command.clear()],
            })],
        })

        pickings = self._order_pickings_by_origin(order)
        self.assertEqual(len(pickings), 1)
        self.assertEqual(pickings.state, "assigned")
        self.assertEqual(pickings.move_ids.product_uom_qty, 3.0)
        self.assertEqual(self._central_free_qty(product), 7.0)

    def test_direct_line_unlink_releases_reservation(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 4.0)])
        self.assertEqual(self._central_free_qty(product), 6.0)

        order.order_line.unlink()

        self.assertFalse(self._order_pickings_by_origin(order))
        self.assertEqual(self._central_free_qty(product), 10.0)

    def test_legacy_detached_picking_is_cancelled_on_recreate(self):
        product = self._product()
        self._seed_stock(product, 10.0)
        order = self._branch_order([(product, 3.0)])
        old_picking = self._central_pickings(order)

        # Simulate pre-fix orphaned data: the moves lost their sale-line link
        # without any cleanup, so the picking detached but stayed reserved.
        old_picking.move_ids.sudo().write({"sale_line_id": False})
        self.env.invalidate_all()
        self.assertFalse(old_picking.sale_id)
        self.assertFalse(order.picking_ids)

        # The next sync must cancel the stray before reserving again.
        order.order_line.product_uom_qty = 5.0

        self.assertEqual(old_picking.state, "cancel")
        pickings = self._order_pickings_by_origin(order)
        self.assertEqual(len(pickings), 1)
        self.assertEqual(pickings.move_ids.product_uom_qty, 5.0)
        self.assertEqual(self._central_free_qty(product), 5.0)

    # ------------------------------------------------------------------
    # Kit (phantom BoM) lines: component moves stay correct on edits
    # ------------------------------------------------------------------
    def _kit_with_components(self):
        if "mrp.bom" not in self.env:
            self.skipTest("mrp is not installed")
        kit = self._product("Central Kit")
        comp_one = self._product("Kit Component 1")
        comp_two = self._product("Kit Component 2")
        self._seed_stock(comp_one, 50.0)
        self._seed_stock(comp_two, 50.0)
        self.env["mrp.bom"].create({
            "product_tmpl_id": kit.product_tmpl_id.id,
            "type": "phantom",
            "product_qty": 1.0,
            "company_id": False,
            "bom_line_ids": [
                Command.create({"product_id": comp_one.id, "product_qty": 1.0}),
                Command.create({"product_id": comp_two.id, "product_qty": 2.0}),
            ],
        })
        return kit, comp_one, comp_two

    def test_kit_line_explodes_once_into_components(self):
        kit, comp_one, comp_two = self._kit_with_components()
        order = self._branch_order([(kit, 2.0)])

        moves = self._central_pickings(order).move_ids.filtered(
            lambda m: m.state != "cancel"
        )
        self.assertEqual(len(moves), 2)
        self.assertEqual(set(moves.mapped("product_id")), {comp_one, comp_two})
        self.assertEqual(
            moves.filtered(lambda m: m.product_id == comp_one).product_uom_qty, 2.0
        )
        self.assertEqual(
            moves.filtered(lambda m: m.product_id == comp_two).product_uom_qty, 4.0
        )

    def test_kit_line_qty_change_scales_components(self):
        kit, comp_one, comp_two = self._kit_with_components()
        order = self._branch_order([(kit, 2.0)])

        order.order_line.product_uom_qty = 3.0

        pickings = self._central_pickings(order)
        self.assertEqual(len(pickings), 1)
        moves = pickings.move_ids.filtered(lambda m: m.state != "cancel")
        self.assertEqual(len(moves), 2)
        self.assertEqual(
            moves.filtered(lambda m: m.product_id == comp_one).product_uom_qty, 3.0
        )
        self.assertEqual(
            moves.filtered(lambda m: m.product_id == comp_two).product_uom_qty, 6.0
        )
        self.assertEqual(pickings.state, "assigned")

    def test_kit_line_removal_releases_components(self):
        kit, comp_one, comp_two = self._kit_with_components()
        order = self._branch_order([(kit, 2.0)])
        self.assertEqual(self._central_free_qty(comp_two), 46.0)

        order.write({"order_line": [Command.delete(order.order_line.id)]})

        self.assertFalse(self._order_pickings_by_origin(order))
        self.assertEqual(self._central_free_qty(comp_one), 50.0)
        self.assertEqual(self._central_free_qty(comp_two), 50.0)
