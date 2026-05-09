from markupsafe import Markup

from odoo import _, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    cc_textile_approval_state = fields.Selection(
        selection=[
            ("pending", "Pending"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("blocked", "Blocked"),
        ],
        string="Textile Approval",
        default="pending",
        tracking=True,
        copy=False,
    )
    cc_textile_details_submitted = fields.Boolean(
        string="B2B Details Submitted",
        default=False,
        copy=False,
        tracking=True,
    )
    cc_textile_business_type = fields.Selection(
        selection=[("retailer", "Retailer"), ("wholesaler", "Wholesaler")],
        string="Business Type",
        tracking=True,
    )
    cc_textile_shop_name = fields.Char(string="Shop / Company Name", tracking=True)
    cc_textile_gst_number = fields.Char(string="GST Number", tracking=True)
    cc_textile_mobile = fields.Char(string="Mobile", tracking=True)
    cc_textile_pincode = fields.Char(string="Pincode")

    def cc_textile_is_approved_for_shop(self):
        self.ensure_one()
        return self.cc_textile_details_submitted and self.cc_textile_approval_state == "approved"

    def cc_textile_can_access_shop(self):
        self.ensure_one()
        users = self.user_ids.filtered(lambda user: not user._is_public())
        return bool(users) and self.cc_textile_is_approved_for_shop()

    def action_cc_textile_approve(self):
        self.write({"cc_textile_approval_state": "approved", "cc_textile_details_submitted": True})
        self._cc_textile_post_state_message(_("Customer approved for website shop access."))

    def action_cc_textile_reject(self):
        self.write({"cc_textile_approval_state": "rejected"})
        self._cc_textile_post_state_message(_("Customer website shop access rejected."))

    def action_cc_textile_block(self):
        self.write({"cc_textile_approval_state": "blocked"})
        self._cc_textile_post_state_message(_("Customer website shop access blocked."))

    def action_cc_textile_set_pending(self):
        self.write({"cc_textile_approval_state": "pending"})
        self._cc_textile_post_state_message(_("Customer moved back to pending review."))

    def _cc_textile_post_state_message(self, body):
        for partner in self:
            partner.message_post(body=body)

    def _cc_textile_reviewer_users(self):
        user_ids = self.env["ir.config_parameter"].sudo().get_param(
            "cc_textile_customer_approval.reviewer_user_ids", ""
        )
        ids = [int(user_id) for user_id in user_ids.split(",") if user_id.strip().isdigit()]
        reviewers = self.env["res.users"].sudo().browse(ids).exists()
        return reviewers or self.env.ref("base.user_admin")

    def _cc_textile_notify_reviewers(self, is_resubmission=False):
        template = self.env.ref(
            "cc_textile_customer_approval.mail_template_customer_review_request",
            raise_if_not_found=False,
        )
        activity_type = self.env.ref("mail.mail_activity_data_todo", raise_if_not_found=False)
        today = fields.Date.context_today(self)
        for partner in self:
            reviewers = partner._cc_textile_reviewer_users()
            partner.message_subscribe(partner_ids=reviewers.mapped("partner_id").ids)
            subject = _("Review updated B2B customer details") if is_resubmission else _("Review new B2B customer details")
            body = Markup("<p>%s</p><p><strong>%s</strong></p>") % (
                subject,
                partner.display_name,
            )
            partner.message_post(body=body, partner_ids=reviewers.mapped("partner_id").ids)
            if template:
                for reviewer in reviewers.filtered("email"):
                    template.sudo().send_mail(
                        partner.id,
                        force_send=True,
                        email_values={"email_to": reviewer.email},
                    )
            if activity_type:
                for reviewer in reviewers:
                    partner.activity_schedule(
                        "mail.mail_activity_data_todo",
                        date_deadline=today,
                        user_id=reviewer.id,
                        summary=subject,
                        note=_("Please review and approve, reject, or block this B2B customer."),
                    )
