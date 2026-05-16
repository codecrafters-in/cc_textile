from markupsafe import Markup

from odoo import _, fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _cc_textile_order_now_notification_users(self):
        self.ensure_one()
        users = self.website_id.cc_textile_order_notification_user_ids
        return users or self.website_id.salesperson_id or self.user_id

    def _cc_textile_notify_order_now_users(self):
        activity_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        today = fields.Date.context_today(self)
        for order in self.filtered("website_id"):
            users = order._cc_textile_order_now_notification_users()
            if not users:
                continue
            order.message_subscribe(partner_ids=users.mapped("partner_id").ids)
            body = Markup("<p>%s</p>") % _(
                "Website order %(order_name)s was confirmed without online payment.",
                order_name=order.name,
            )
            order.message_post(body=body, partner_ids=users.mapped("partner_id").ids)
            if activity_type:
                for user in users:
                    order.activity_schedule(
                        "mail.mail_activity_data_todo",
                        date_deadline=today,
                        user_id=user.id,
                        summary=_("Review website order"),
                        note=_("This website order was confirmed through Order Now without online payment."),
                    )
