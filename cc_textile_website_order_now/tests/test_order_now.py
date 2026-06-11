import base64
import io

from werkzeug.datastructures import FileStorage

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from odoo.addons.website_sale.models.website import CART_SESSION_CACHE_KEY
from odoo.addons.website_sale.tests.common import MockRequest, WebsiteSaleCommon
from odoo.addons.cc_textile_website_order_now.controllers.main import WebsiteSaleOrderNow
from odoo.addons.cc_textile_website_order_now.tests.test_tax_identity import PAN_IMAGE, VALID_PAN


@tagged("post_install", "-at_install", "cc_textile_website_order_now")
class TestWebsiteOrderNow(WebsiteSaleCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.controller = WebsiteSaleOrderNow()
        cls.website.cc_textile_order_without_payment = True
        cls.notification_user = new_test_user(
            cls.env,
            login="cc_textile_order_now_reviewer",
            groups="base.group_user,mail.group_mail_notification_type_inbox",
            name="Order Now Reviewer",
        )
        cls.approval_manager = new_test_user(
            cls.env,
            login="cc_textile_order_now_manager",
            groups="sales_team.group_sale_manager,stock.group_stock_user",
            name="Order Now Manager",
        )
        cls.website.cc_textile_order_notification_user_ids = cls.notification_user
        cls.free_delivery.write({"website_published": True})
        cls.main_warehouse = cls.env.user._get_default_warehouse_id()
        cls.branch_company = cls.env["res.company"].create({
            "name": "Order Now Branch",
        })
        cls.branch_warehouse = cls.env["stock.warehouse"].search([
            ("company_id", "=", cls.branch_company.id),
        ], limit=1)
        if not cls.branch_warehouse:
            cls.branch_warehouse = cls.env["stock.warehouse"].with_company(cls.branch_company).create({
                "name": "Order Now Branch",
                "code": "ONB",
                "company_id": cls.branch_company.id,
            })
        (cls.env.user | cls.approval_manager | cls.notification_user).write({
            "company_ids": [Command.link(cls.branch_company.id)],
        })
        cls.order_partner = cls.env["res.partner"].create({
            "name": "Order Now Customer",
            "email": "order-now-customer@example.com",
            "phone": "+1 555 123 4567",
            "street": "215 Vine St",
            "city": "Scranton",
            "zip": "18503",
            "country_id": cls.env.ref("base.us").id,
            "state_id": cls.env.ref("base.state_us_39").id,
        })
        cls.order_partner._cc_textile_set_pan(VALID_PAN, PAN_IMAGE)

    @classmethod
    def _create_order_now_product(cls, name="Order Now Product", qty=5.0, price=100.0):
        product = cls.env["product.product"].create({
            "name": name,
            "sale_ok": True,
            "is_storable": True,
            "website_published": True,
            "allow_out_of_stock_order": False,
            "lst_price": price,
        })
        cls.env["stock.quant"].with_context(inventory_mode=True).create({
            "product_id": product.id,
            "inventory_quantity": qty,
            "location_id": cls.main_warehouse.lot_stock_id.id,
        }).action_apply_inventory()
        return product

    def _create_order(self, product, qty=1.0, partner=None):
        partner = partner or self.order_partner
        return self.env["sale.order"].create({
            "partner_id": partner.id,
            "partner_invoice_id": partner.id,
            "partner_shipping_id": partner.id,
            "website_id": self.website.id,
            "carrier_id": self.free_delivery.id,
            "order_line": [Command.create({
                "product_id": product.id,
                "product_uom_qty": qty,
            })],
        })

    def _confirm_order_now(self, order):
        with MockRequest(self.env, website=self.website, sale_order_id=order.id) as req:
            req.cart = order
            response = self.controller.cc_textile_order_now_confirm()
        return response, req

    def _set_picking_done_quantities(self, picking):
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
            move.picked = True

    def _approval_note(self, order, author, text):
        return self.env["mail.message"].search([
            ("model", "=", "sale.order"),
            ("res_id", "=", order.id),
            ("author_id", "=", author.partner_id.id),
            ("body", "ilike", text),
        ], limit=1)

    def _order_message(self, order, text):
        return self.env["mail.message"].search([
            ("model", "=", "sale.order"),
            ("res_id", "=", order.id),
            ("body", "ilike", text),
        ], limit=1)

    def _order_message_by_subtype(self, order, text, subtype_xmlid):
        return self.env["mail.message"].search([
            ("model", "=", "sale.order"),
            ("res_id", "=", order.id),
            ("body", "ilike", text),
            ("subtype_id", "=", self.env.ref(subtype_xmlid).id),
        ], limit=1)

    def _reject_order(self, order, reason=None, note=None, send_email=False):
        action = order.with_user(self.approval_manager).action_cc_textile_reject_order_now()
        wizard = Form(self.env[action["res_model"]].with_user(self.approval_manager).with_context(action["context"]))
        if reason:
            wizard.reason_id = reason
        if note:
            wizard.note = note
        wizard = wizard.save()
        if send_email:
            return wizard.action_send_and_reject()
        return wizard.action_reject()

    def test_order_now_creates_pending_draft_and_notifies_user(self):
        product = self._create_order_now_product(qty=3.0)
        order = self._create_order(product, qty=2.0)

        response, req = self._confirm_order_now(order)

        self.assertEqual(response.location, "/shop/confirmation")
        self.assertEqual(order.state, "draft")
        self.assertTrue(order.cc_textile_order_now_requires_approval)
        self.assertEqual(order.cc_textile_order_now_approval_state, "pending")
        self.assertEqual(order.cc_textile_order_now_source, "website")
        self.assertEqual(order.cc_textile_order_now_stock_company_id, self.main_warehouse.company_id)
        self.assertEqual(order.cc_textile_order_now_stock_warehouse_id, self.main_warehouse)
        self.assertEqual(len(order.picking_ids), 1)
        self.assertEqual(order.picking_ids.company_id, self.main_warehouse.company_id)
        self.assertEqual(order.picking_ids.location_id, self.main_warehouse.lot_stock_id)
        self.assertEqual(order.picking_ids.state, "assigned")
        activity = self.env["mail.activity"].search([
            ("res_model", "=", "sale.order"),
            ("res_id", "=", order.id),
            ("user_id", "=", self.notification_user.id),
        ])
        self.assertTrue(activity)
        message = self.env["mail.message"].search([
            ("model", "=", "sale.order"),
            ("res_id", "=", order.id),
            ("body", "ilike", "please check this website order"),
        ], limit=1)
        self.assertTrue(message)
        self.assertEqual(message.subtype_id, self.env.ref("mail.mt_note"))
        self.assertIn("@Order Now Reviewer", message.body)
        self.assertIn(self.notification_user.partner_id, message.partner_ids)
        self.assertTrue(self._order_message(order, "waiting for approval"))
        self.assertFalse(self._order_message(order, "has been confirmed"))
        self.assertEqual(req.session.get("sale_last_order_id"), order.id)
        self.assertFalse(req.session.get(CART_SESSION_CACHE_KEY))
        self.assertEqual(req.session.get("website_sale_cart_quantity"), 0)
        self.assertFalse(req.cart)

    def _create_partner_without_identity(self, name, email):
        return self.env["res.partner"].create({
            "name": name,
            "email": email,
            "phone": "+1 555 987 6543",
            "street": "220 Vine St",
            "city": "Scranton",
            "zip": "18503",
            "country_id": self.env.ref("base.us").id,
            "state_id": self.env.ref("base.state_us_39").id,
        })

    def test_order_now_blocked_without_tax_identity(self):
        product = self._create_order_now_product("No Identity Product")
        partner = self._create_partner_without_identity(
            "No Identity Customer", "no-identity@example.com"
        )
        order = self._create_order(product, partner=partner)

        response, _req = self._confirm_order_now(order)

        self.assertIn("/shop/payment?cc_textile_pan_error=", response.location)
        self.assertEqual(order.state, "draft")
        self.assertNotEqual(order.cc_textile_order_now_approval_state, "pending")
        self.assertEqual(partner._cc_textile_get_tax_identity(), {})

    def test_order_now_saves_submitted_pan(self):
        product = self._create_order_now_product("Submitted PAN Product")
        partner = self._create_partner_without_identity(
            "Submitted PAN Customer", "submitted-pan@example.com"
        )
        order = self._create_order(product, partner=partner)
        pan_file = FileStorage(
            stream=io.BytesIO(base64.b64decode(PAN_IMAGE)),
            filename="pan.png",
            content_type="image/png",
        )

        with MockRequest(self.env, website=self.website, sale_order_id=order.id) as req:
            req.cart = order
            response = self.controller.cc_textile_order_now_confirm(
                cc_textile_pan_number=" aaapa1234a ",
                cc_textile_pan_image=pan_file,
            )

        self.assertEqual(response.location, "/shop/confirmation")
        self.assertEqual(order.cc_textile_order_now_approval_state, "pending")
        self.assertEqual(partner.l10n_in_pan_entity_id.name, VALID_PAN)
        self.assertTrue(partner.cc_textile_pan_image)

    def test_pending_orders_portal_domain(self):
        from odoo.addons.cc_textile_website_order_now.controllers.portal import (
            CcTextileOrderNowPortal,
        )
        portal_controller = CcTextileOrderNowPortal()
        product = self._create_order_now_product("Pending Portal Product", qty=5.0)
        order = self._create_order(product)
        domain = portal_controller._cc_textile_prepare_pending_orders_domain(self.order_partner)

        self.assertFalse(self.env["sale.order"].search(domain))

        response, _req = self._confirm_order_now(order)
        self.assertEqual(response.location, "/shop/confirmation")
        self.assertIn(order, self.env["sale.order"].search(domain))
        self.assertTrue(order.access_token)

        order.with_user(self.approval_manager).action_cc_textile_approve_order_now()
        self.assertFalse(self.env["sale.order"].search(domain))

    def test_order_now_pending_draft_is_not_reused_as_abandoned_cart(self):
        product = self._create_order_now_product("Pending Cart Product", qty=3.0)
        order = self._create_order(product, qty=2.0, partner=self.env.user.partner_id)
        order.write({
            "cc_textile_order_now_requires_approval": True,
            "cc_textile_order_now_approval_state": "pending",
        })

        with MockRequest(self.env, website=self.website) as req:
            self.assertFalse(req.cart)
            self.assertFalse(req.session.get(CART_SESSION_CACHE_KEY))
            self.assertEqual(req.session.get("website_sale_cart_quantity"), 0)

    def test_order_now_delivery_is_blocked_until_manager_approval(self):
        product = self._create_order_now_product("Approval Product", qty=2.0)
        order = self._create_order(product)
        self._confirm_order_now(order)

        self.assertEqual(order.state, "draft")
        picking = order.picking_ids
        self.assertEqual(picking.state, "assigned")
        with self.assertRaises(UserError):
            picking.button_validate()

        order.with_user(self.approval_manager).write({"company_id": self.branch_company.id})
        self.assertEqual(order.company_id, self.branch_company)
        self.assertEqual(order.warehouse_id.company_id, self.branch_company)
        self.assertEqual(order.picking_ids, picking)

        order.with_user(self.approval_manager).action_cc_textile_approve_order_now()
        self.assertEqual(order.state, "sale")
        self.assertEqual(len(order.picking_ids), 1)
        self.assertEqual(picking.company_id, self.main_warehouse.company_id)
        self.assertEqual(picking.location_id, self.main_warehouse.lot_stock_id)
        self.assertEqual(order.cc_textile_order_now_approval_state, "approved")
        self.assertTrue(picking)
        self.assertTrue(self._approval_note(order, self.approval_manager, "Website order approved"))
        self.assertTrue(self._order_message(order, "has been confirmed"))
        self.assertFalse(self.env["mail.activity"].search([
            ("res_model", "=", "sale.order"),
            ("res_id", "=", order.id),
            ("user_id", "=", self.notification_user.id),
        ]))

        self._set_picking_done_quantities(picking)
        picking.button_validate()
        self.assertEqual(picking.state, "done")

    def test_order_now_rejection_cancels_order_and_releases_reserved_stock(self):
        product = self._create_order_now_product("Rejected Product", qty=2.0)
        order = self._create_order(product)
        self._confirm_order_now(order)

        reason = self.env.ref("cc_textile_website_order_now.reject_reason_stock_not_available")
        self._reject_order(order, reason=reason, note="Need to check stock manually.")

        self.assertEqual(order.cc_textile_order_now_approval_state, "rejected")
        self.assertTrue(self._approval_note(order, self.approval_manager, "Website order rejected"))
        self.assertEqual(order.cc_textile_order_now_rejection_reason_id, reason)
        self.assertTrue(self._order_message_by_subtype(order, "Need to check stock manually.", "mail.mt_note"))
        self.assertEqual(order.state, "cancel")
        self.assertEqual(order.picking_ids.state, "cancel")

    def test_order_now_send_and_reject_sends_customer_reason_without_internal_note(self):
        product = self._create_order_now_product("Send Rejected Product", qty=2.0)
        order = self._create_order(product)
        self._confirm_order_now(order)
        reason = self.env.ref("cc_textile_website_order_now.reject_reason_customer_details_incomplete")

        self._reject_order(order, reason=reason, note="Internal stock check only.", send_email=True)

        self.assertEqual(order.cc_textile_order_now_approval_state, "rejected")
        customer_message = self._order_message_by_subtype(order, "was not approved", "mail.mt_comment")
        self.assertTrue(customer_message)
        self.assertIn(reason.name, customer_message.body)
        self.assertNotIn("Internal stock check only.", customer_message.body)
        self.assertTrue(self._order_message_by_subtype(order, "Internal stock check only.", "mail.mt_note"))

    def test_order_now_invoice_is_blocked_until_approval(self):
        product = self._create_order_now_product("Invoice Block Product", qty=2.0)
        order = self._create_order(product)
        self._confirm_order_now(order)

        with self.assertRaises(UserError):
            order._create_invoices()

        wizard = self.env["sale.advance.payment.inv"].create({
            "sale_order_ids": [Command.set(order.ids)],
            "advance_payment_method": "fixed",
            "fixed_amount": 10.0,
        })
        with self.assertRaises(UserError):
            wizard.create_invoices()

        order.with_user(self.approval_manager).action_cc_textile_approve_order_now()
        order._create_invoices()
        self.assertTrue(order.invoice_ids)

    def test_order_now_reject_wizard_cancel_does_not_change_order(self):
        product = self._create_order_now_product("Cancel Reject Product", qty=2.0)
        order = self._create_order(product)
        self._confirm_order_now(order)
        action = order.with_user(self.approval_manager).action_cc_textile_reject_order_now()
        wizard = Form(self.env[action["res_model"]].with_user(self.approval_manager).with_context(action["context"])).save()

        result = {"type": "ir.actions.act_window_close"}

        self.assertEqual(result, {"type": "ir.actions.act_window_close"})
        self.assertTrue(wizard)
        self.assertEqual(order.cc_textile_order_now_approval_state, "pending")
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.picking_ids.state, "assigned")

    def test_order_now_rejection_is_blocked_after_delivery(self):
        product = self._create_order_now_product("Delivered Product", qty=2.0)
        order = self._create_order(product)
        self._confirm_order_now(order)
        order.with_user(self.approval_manager).action_cc_textile_approve_order_now()
        picking = order.picking_ids
        self._set_picking_done_quantities(picking)
        picking.button_validate()
        order.write({"cc_textile_order_now_approval_state": "pending"})

        with self.assertRaises(UserError):
            self._reject_order(order)

    def test_order_now_route_is_disabled_when_setting_is_off(self):
        product = self._create_order_now_product("Standard Payment Product", qty=1.0)
        order = self._create_order(product)
        self.website.cc_textile_order_without_payment = False

        with MockRequest(self.env, website=self.website, sale_order_id=order.id) as req:
            req.cart = order
            response = self.controller.cc_textile_order_now_confirm()

        self.assertEqual(response.location, "/shop/payment")
        self.assertEqual(order.state, "draft")
        self.assertFalse(order.cc_textile_order_now_requires_approval)

    def test_order_now_blocks_unavailable_stock(self):
        product = self._create_order_now_product("Unavailable Product", qty=1.0)
        order = self._create_order(product, qty=2.0)

        with MockRequest(self.env, website=self.website, sale_order_id=order.id) as req, self.assertRaises(ValidationError):
            req.cart = order
            self.controller.cc_textile_order_now_confirm()

        self.assertEqual(order.state, "draft")

    def test_manual_sale_order_delivery_is_not_blocked_by_website_approval(self):
        product = self._create_order_now_product("Manual Sale Product", qty=1.0)
        order = self._create_order(product)
        order.write({"website_id": False})
        order.action_confirm()
        picking = order.picking_ids

        self._set_picking_done_quantities(picking)
        picking.button_validate()

        self.assertEqual(picking.state, "done")
