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
    cc_textile_order_now_rejection_reason_id = fields.Many2one(
        "cc.textile.website.order.reject.reason",
        string="Website Rejection Reason",
        copy=False,
        readonly=True,
        tracking=True,
    )

    def _cc_textile_order_now_notification_users(self):
        self.ensure_one()
        users = self.website_id.cc_textile_order_notification_user_ids
        users = users.filtered(lambda user: not user.share)
        fallback_users = (self.website_id.salesperson_id or self.user_id).filtered(lambda user: not user.share)
        return users or fallback_users

    def _cc_textile_mark_order_now_pending(self):
        self.write({
            "cc_textile_order_now_requires_approval": True,
            "cc_textile_order_now_approval_state": "pending",
        })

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
                    "Website order %(order_name)s was confirmed without online payment.",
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
                        note=_("This website order was confirmed through Order Now without online payment."),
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

    def action_cc_textile_approve_order_now(self):
        self._cc_textile_check_order_now_approval_manager()
        self._cc_textile_check_order_now_pending()
        self.write({
            "cc_textile_order_now_approval_state": "approved",
        })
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
