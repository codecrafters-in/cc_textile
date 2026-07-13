from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    cc_textile_order_now_requires_approval = fields.Boolean(
        string="Website Approval Required",
        copy=False,
        readonly=True,
        tracking=True,
    )
    cc_textile_order_now_approval_state = fields.Selection(
        [
            ("pending", "Pending"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ],
        string="Website Approval",
        copy=False,
        readonly=True,
        tracking=True,
    )
    cc_textile_order_now_source = fields.Selection(
        [
            ("website", "Website"),
            ("tablet", "Tablet"),
        ],
        string="Order Now Source",
        default="website",
        copy=False,
        readonly=True,
    )
    cc_textile_order_now_rejection_reason_id = fields.Many2one(
        "cc.textile.website.order.reject.reason",
        string="Website Rejection Reason",
        copy=False,
        readonly=True,
        tracking=True,
    )
    cc_textile_order_now_stock_company_id = fields.Many2one(
        "res.company",
        string="Website Stock Company",
        copy=False,
        readonly=True,
    )
    cc_textile_order_now_stock_warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Website Stock Warehouse",
        copy=False,
        readonly=True,
    )

    def _cc_textile_default_warehouse_for_company(self, company):
        self.ensure_one()
        default_warehouse_id = self.env["ir.default"].with_company(
            company.id
        )._get_model_defaults("sale.order").get("warehouse_id")
        if default_warehouse_id:
            return self.env["stock.warehouse"].browse(default_warehouse_id)
        return self.user_id.with_company(company)._get_default_warehouse_id()

    def write(self, vals):
        values = dict(vals)
        if "company_id" in values and "warehouse_id" not in values:
            for order in self:
                if (
                    order.cc_textile_order_now_requires_approval
                    and order.cc_textile_order_now_approval_state == "pending"
                    and order.state in ("draft", "sent")
                ):
                    company = self.env["res.company"].browse(values["company_id"])
                    warehouse = order._cc_textile_default_warehouse_for_company(company)
                    if warehouse:
                        values["warehouse_id"] = warehouse.id
                    break
        return super().write(values)

    def _cc_textile_order_now_notification_users(self):
        self.ensure_one()
        users = self.website_id.cc_textile_order_notification_user_ids
        users = users.filtered(lambda user: not user.share)
        fallback_users = (self.website_id.salesperson_id or self.user_id).filtered(lambda user: not user.share)
        return users or fallback_users

    def _cc_textile_mark_order_now_pending(self, source="website"):
        for order in self:
            warehouse = order.website_id.warehouse_id or order.warehouse_id
            if not warehouse:
                raise UserError(_("Configure a warehouse on the website before using Order Now."))
            order.write({
                "cc_textile_order_now_requires_approval": True,
                "cc_textile_order_now_approval_state": "pending",
                "cc_textile_order_now_source": source,
                "cc_textile_order_now_stock_company_id": warehouse.company_id.id,
                "cc_textile_order_now_stock_warehouse_id": warehouse.id,
            })
            order._cc_textile_create_order_now_stock_reservation()

    def _cc_textile_order_now_stock_lines(self):
        self.ensure_one()
        return self.order_line.filtered(
            lambda line: not line.display_type
            and not line.is_delivery
            and line.product_id.type == "consu"
            and line.product_uom_qty > 0
        )

    def _cc_textile_cancel_detached_reservation_pickings(self):
        """Cancel reservation pickings that lost their link to this order.

        The reservation picking is tied to the order only through its moves'
        ``sale_line_id``; when every linked sale line is deleted, the picking's
        ``sale_id`` recomputes to False and it drops out of ``picking_ids``
        while staying in ready state — silently holding the reservation. Find
        such strays by origin and release them.
        """
        for order in self:
            detached = self.env["stock.picking"].sudo().search([
                ("origin", "=", order.name),
                ("sale_id", "=", False),
                ("picking_type_code", "=", "outgoing"),
                ("state", "not in", ("done", "cancel")),
            ]).filtered(lambda picking: not picking.move_ids.sale_line_id)
            if detached:
                detached.action_cancel()

    def _cc_textile_create_order_now_stock_reservation(self):
        for order in self:
            if order.picking_ids.filtered(lambda picking: picking.state != "cancel"):
                continue
            order._cc_textile_cancel_detached_reservation_pickings()
            warehouse = order.cc_textile_order_now_stock_warehouse_id
            if not warehouse:
                raise UserError(_("Configure a website stock warehouse before reserving this order."))
            picking_type = warehouse.out_type_id
            customer_location = order.partner_shipping_id.property_stock_customer
            stock_location = warehouse.lot_stock_id
            move_values = []
            for line in order._cc_textile_order_now_stock_lines():
                move_values.append((0, 0, {
                    "description_picking": line.name,
                    "product_id": line.product_id.id,
                    "product_uom_qty": line.product_uom_qty,
                    "product_uom": line.product_uom_id.id,
                    "location_id": stock_location.id,
                    "location_dest_id": customer_location.id,
                    "company_id": warehouse.company_id.id,
                    "picking_type_id": picking_type.id,
                    "warehouse_id": warehouse.id,
                    "sale_line_id": line.id,
                    "origin": order.name,
                    "partner_id": order.partner_shipping_id.id,
                }))
            if not move_values:
                continue
            picking = self.env["stock.picking"].with_company(warehouse.company_id).sudo().create({
                "partner_id": order.partner_shipping_id.id,
                "picking_type_id": picking_type.id,
                "location_id": stock_location.id,
                "location_dest_id": customer_location.id,
                "origin": order.name,
                "move_ids": move_values,
            })
            picking.action_confirm()
            picking.action_assign()
            order.message_post(
                body=_(
                    "Reserved website order stock from %(warehouse)s.",
                    warehouse=warehouse.display_name,
                ),
                subtype_xmlid="mail.mt_note",
            )

    def _cc_textile_send_order_now_pending_email(self):
        template = self.env.ref(
            "cc_textile_website_order_now.mail_template_order_now_pending_approval",
            raise_if_not_found=False,
        )
        if template:
            for order in self:
                order._send_order_notification_mail(template, allow_deferred_sending=False)

    def _cc_textile_send_order_now_rejection_email(self):
        template = self.env.ref(
            "cc_textile_website_order_now.mail_template_order_now_rejected",
            raise_if_not_found=False,
        )
        if template:
            for order in self:
                order._send_order_notification_mail(template, allow_deferred_sending=False)

    def _cc_textile_notify_order_now_users(self):
        activity_xmlid = "cc_textile_website_order_now.mail_activity_type_website_order_approval"
        activity_type = self.env.ref(activity_xmlid, raise_if_not_found=False)
        today = fields.Date.context_today(self)
        for order in self.filtered("website_id"):
            users = order._cc_textile_order_now_notification_users()
            if not users:
                continue
            partner_ids = users.mapped("partner_id").ids
            user_mentions = Markup(" ").join(
                Markup("%s") % user.partner_id._get_html_link(title=f"@{user.name}")
                for user in users
            )
            order.message_subscribe(partner_ids=partner_ids)
            body = Markup("<p>%s</p><p>%s %s</p>") % (
                _(
                    "Website order %(order_name)s was submitted without online payment.",
                    order_name=order.name,
                ),
                user_mentions,
                _("please check this website order."),
            )
            order.message_post(body=body, partner_ids=partner_ids, subtype_xmlid="mail.mt_note")
            if activity_type:
                for user in users:
                    order.activity_schedule(
                        activity_xmlid,
                        date_deadline=today,
                        user_id=user.id,
                        note=_("This website order was submitted through Order Now without online payment."),
                    )

    def _cc_textile_check_order_now_approval_manager(self):
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only Sales Managers can approve or reject website orders."))

    def _cc_textile_check_order_now_pending(self):
        invalid_orders = self.filtered(
            lambda order: not order.cc_textile_order_now_requires_approval
            or order.cc_textile_order_now_approval_state != "pending"
        )
        if invalid_orders:
            raise UserError(_("Only pending website orders can be approved or rejected."))

    def _cc_textile_clear_order_now_approval_activities(self):
        self.activity_unlink([
            "cc_textile_website_order_now.mail_activity_type_website_order_approval"
        ])

    def _cc_textile_post_order_now_approval_note(self, body):
        for order in self:
            order.message_post(body=body, subtype_xmlid="mail.mt_note")

    def _cc_textile_check_order_now_can_reject(self):
        done_pickings = self.picking_ids.filtered(lambda picking: picking.state == "done")
        if done_pickings:
            raise UserError(_("You cannot reject a website order after delivery is done. Create a return instead."))
        posted_invoices = self.invoice_ids.filtered(lambda invoice: invoice.state == "posted")
        if posted_invoices:
            raise UserError(_("You cannot reject a website order with posted invoices. Create a credit note first."))

    def _cc_textile_check_order_now_invoice_allowed(self):
        blocked_orders = self.filtered(
            lambda order: order.cc_textile_order_now_requires_approval
            and order.cc_textile_order_now_approval_state != "approved"
        )
        if blocked_orders:
            raise UserError(_(
                "You cannot invoice website orders before approval: %s",
                ", ".join(blocked_orders.mapped("name")),
            ))

    def _create_invoices(self, *args, **kwargs):
        self._cc_textile_check_order_now_invoice_allowed()
        return super()._create_invoices(*args, **kwargs)

    def _cc_textile_check_order_now_confirm_allowed(self):
        blocked_orders = self.filtered(
            lambda order: order.cc_textile_order_now_requires_approval
            and order.cc_textile_order_now_approval_state != "approved"
        )
        if blocked_orders:
            raise UserError(_(
                "You cannot confirm website orders before approval: %s",
                ", ".join(blocked_orders.mapped("name")),
            ))

    def action_confirm(self):
        self._cc_textile_check_order_now_confirm_allowed()
        return super().action_confirm()

    def action_cc_textile_approve_order_now(self):
        self._cc_textile_check_order_now_approval_manager()
        self._cc_textile_check_order_now_pending()
        self.write({
            "cc_textile_order_now_approval_state": "approved",
        })
        orders_to_confirm = self.filtered(lambda order: order.state in ("draft", "sent"))
        if orders_to_confirm:
            orders_to_confirm.with_context(skip_procurement=True).action_confirm()
        self._cc_textile_clear_order_now_approval_activities()
        self._send_order_confirmation_mail()
        body = Markup("<p>%s</p>") % _(
            "Website order approved by %(user)s.",
            user=self.env.user.partner_id._get_html_link(title=f"@{self.env.user.name}"),
        )
        self._cc_textile_post_order_now_approval_note(body)
        return True

    def action_cc_textile_reject_order_now(self):
        self.ensure_one()
        self._cc_textile_check_order_now_approval_manager()
        self._cc_textile_check_order_now_pending()
        return {
            "type": "ir.actions.act_window",
            "name": _("Reject Website Order"),
            "res_model": "cc.textile.website.order.reject.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_order_id": self.id,
                "dialog_size": "medium",
            },
        }

    def _cc_textile_reject_order_now(self, reason=False, note=False, send_email=False):
        self._cc_textile_check_order_now_approval_manager()
        self._cc_textile_check_order_now_pending()
        self._cc_textile_check_order_now_can_reject()
        self.write({
            "cc_textile_order_now_approval_state": "rejected",
            "cc_textile_order_now_rejection_reason_id": reason.id if reason else False,
        })
        self._cc_textile_clear_order_now_approval_activities()
        locked_orders = self.filtered("locked")
        if locked_orders:
            locked_orders.action_unlock()
        self.action_cancel()

        note_parts = [Markup("<p>%s</p>") % _(
            "Website order rejected by %(user)s. The order was cancelled and reserved stock was released.",
            user=self.env.user.partner_id._get_html_link(title=f"@{self.env.user.name}"),
        )]
        if reason:
            note_parts.append(Markup("<p><strong>%s</strong> %s</p>") % (
                _("Reason:"),
                reason.display_name,
            ))
        if note:
            note_parts.append(Markup("<p><strong>%s</strong><br/>%s</p>") % (
                _("Note:"),
                note,
            ))
        if send_email:
            note_parts.append(Markup("<p>%s</p>") % _("A rejection email was sent to the customer."))
            self._cc_textile_send_order_now_rejection_email()
        body = Markup("").join(note_parts)
        self._cc_textile_post_order_now_approval_note(body)
        return True

    def _track_get_default_log_message(self, tracked_fields):
        if "cc_textile_order_now_approval_state" in tracked_fields:
            return _("Website approval status updated")
        return super()._track_get_default_log_message(tracked_fields)


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def unlink(self):
        # Reservation pickings created while the order is still draft (website
        # Order Now, tablet, central stock) hang on the lines only through
        # stock.move.sale_line_id. Deleting a line merely nulls that link, so
        # the reservation move would survive in ready state — and once the last
        # linked line is gone the whole picking detaches from the order and
        # keeps stock reserved forever. Capture the moves first, release them
        # after the deletion.
        moves = self.env["stock.move"].sudo().search([
            ("sale_line_id", "in", self.ids),
            ("state", "not in", ("done", "cancel")),
        ])
        pickings = moves.picking_id
        res = super().unlink()
        moves = moves.exists().filtered(lambda move: move.state not in ("done", "cancel"))
        if moves:
            moves._action_cancel()
        for picking in pickings.exists():
            # All moves cancelled -> the picking state already computes to
            # "cancel"; keep the cancelled moves so it stays that way (an
            # empty picking would fall back to draft). When other lines keep
            # the picking alive, drop our cancelled moves for a clean list.
            if picking.state in ("done", "cancel"):
                continue
            if picking.move_ids.filtered(lambda move: move.state not in ("done", "cancel")):
                (moves & picking.move_ids).filtered(lambda move: move.state == "cancel").unlink()
            else:
                picking.action_cancel()
        return res
