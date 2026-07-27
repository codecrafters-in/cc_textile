import logging

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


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
        selection=[
            ("wholesaler", "Wholesaler"),
            ("semi_wholesaler", "Semi Wholesaler"),
            ("retailer", "Retailer"),
        ],
        string="Business Type",
        tracking=True,
        help="Business type the customer declares on the approval form. "
        "Pre-fills the Customer Type a reviewer assigns.",
    )
    cc_textile_customer_type_id = fields.Many2one(
        "cc.textile.customer.type",
        string="Customer Type",
        tracking=True,
    )
    cc_textile_gst_available = fields.Boolean(
        string="GST Number Available",
        tracking=True,
    )
    cc_textile_interested_product = fields.Selection(
        selection=[
            ("kurti", "Kurti"),
            ("3pcs", "3 Pcs"),
            ("cord_set", "Cord Set"),
            ("all", "All"),
            ("other", "Other"),
        ],
        string="Interested Product",
        tracking=True,
    )
    cc_textile_interested_product_other = fields.Char(
        string="Other Requirement",
    )
    cc_textile_rejection_reason = fields.Text(
        string="Rejection Reason",
        copy=False,
        tracking=True,
        help="Reason shared with the customer when the account is rejected.",
    )

    @api.model
    def _get_frontend_writable_fields(self):
        return super()._get_frontend_writable_fields()

    @api.onchange("cc_textile_customer_type_id")
    def _onchange_cc_textile_customer_type_id(self):
        for partner in self:
            pricelist = partner.cc_textile_customer_type_id.pricelist_id
            if pricelist:
                partner.property_product_pricelist = pricelist

    def write(self, vals):
        res = super().write(vals)
        if "cc_textile_customer_type_id" in vals:
            self._cc_textile_apply_customer_type_pricelist()
        return res

    def _cc_textile_customer_type_pricelist_companies(self, pricelist):
        """Companies the customer-type pricelist must be stored for.

        A shared pricelist (no company) prices sales from every company, so it is
        stored for all of them. A company-owned pricelist is only valid in its own
        company — storing it elsewhere would break the check_company domain on
        ``sale.order.pricelist_id``.
        """
        if pricelist.company_id:
            return pricelist.company_id
        return self.env["res.company"].sudo().search([])

    def _cc_textile_apply_customer_type_pricelist(self, companies=None):
        """Store the customer type's pricelist for every company it is valid in.

        ``companies`` restricts the write to a subset (used when a new company is
        created and only that one needs filling in).

        ``property_product_pricelist`` is not a plain field: it writes through to
        ``specific_property_product_pricelist``, which is ``company_dependent=True``.
        Assigning it while working in one company therefore leaves every *other*
        company falling back to the country/global default pricelist, so an order
        raised from a branch would price off the wrong list even though the customer
        type — and the pricelist itself — are company-agnostic.
        """
        for partner in self:
            pricelist = partner.cc_textile_customer_type_id.pricelist_id
            if not pricelist:
                continue
            targets = partner._cc_textile_customer_type_pricelist_companies(pricelist)
            if companies is not None:
                targets &= companies
            for company in targets:
                scoped = partner.with_company(company)
                if scoped.property_product_pricelist != pricelist:
                    scoped.property_product_pricelist = pricelist

    def _cc_textile_customer_type_from_business_type(self):
        """Match the self-declared business type to a Customer Type by code."""
        self.ensure_one()
        code = self.cc_textile_business_type
        if not code:
            return self.env["cc.textile.customer.type"]
        return self.env["cc.textile.customer.type"].sudo().search(
            [("code", "=", code)], limit=1
        )

    def cc_textile_is_approved_for_shop(self):
        self.ensure_one()
        return self.cc_textile_details_submitted and self.cc_textile_approval_state == "approved"

    def cc_textile_is_locked_for_edit(self):
        """The submitted B2B record is read-only while it is awaiting review
        ('pending') or has been blocked. The customer may edit again only once
        approved -- or before the first submission, or after a rejection so they
        can fix and resubmit. Editing an approved record sends it back to pending.
        """
        self.ensure_one()
        return self.cc_textile_details_submitted and self.cc_textile_approval_state in ("pending", "blocked")

    def _can_be_edited_by_current_customer(self, **kwargs):
        # This portal/website hook is only ever called from the frontend address
        # flows, so we can lock the record purely on its approval state without
        # worrying about backend writes (reviewers edit through the backend, which
        # never goes through here).
        can = super()._can_be_edited_by_current_customer(**kwargs)
        if can and self.cc_textile_is_locked_for_edit():
            return False
        return can

    def action_cc_textile_approve(self):
        for partner in self:
            customer_type = partner.cc_textile_customer_type_id
            if not customer_type:
                raise UserError(_("Select a customer type before approving this customer."))
            if not customer_type.pricelist_id:
                raise UserError(_("Set a pricelist on customer type '%s' before approving this customer.", customer_type.display_name))
        self.write({
            "cc_textile_approval_state": "approved",
            "cc_textile_details_submitted": True,
            "cc_textile_rejection_reason": False,
        })
        self._cc_textile_apply_customer_type_pricelist()
        self._cc_textile_post_state_message(_("Customer approved for website shop access."))
        self._cc_textile_send_whatsapp("approved")

    def action_cc_textile_open_reject_wizard(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Reject B2B Customer"),
            "res_model": "cc.textile.reject.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "active_model": "res.partner",
                "active_id": self.id,
                "active_ids": self.ids,
            },
        }

    def action_cc_textile_reject(self, reason=False):
        vals = {"cc_textile_approval_state": "rejected"}
        # ``reason is not False`` lets a caller explicitly clear the reason while
        # a plain button click (no argument) keeps any existing reason untouched.
        if reason is not False:
            vals["cc_textile_rejection_reason"] = reason or False
        self.write(vals)
        for partner in self:
            partner_reason = reason if reason is not False else partner.cc_textile_rejection_reason
            if partner_reason:
                partner.message_post(body=_("Customer website shop access rejected. Reason: %s", partner_reason))
                partner._cc_textile_send_whatsapp("rejected", values={"reason": partner_reason})
            else:
                partner.message_post(body=_("Customer website shop access rejected."))
                partner._cc_textile_send_whatsapp("rejected_no_reason")

    def action_cc_textile_block(self):
        self.write({"cc_textile_approval_state": "blocked"})
        self._cc_textile_post_state_message(_("Customer website shop access blocked."))

    def action_cc_textile_set_pending(self):
        self.write({
            "cc_textile_approval_state": "pending",
            "cc_textile_rejection_reason": False,
        })
        self._cc_textile_post_state_message(_("Customer moved back to pending review."))

    def _cc_textile_post_state_message(self, body):
        for partner in self:
            partner.message_post(body=body)

    def _cc_textile_send_whatsapp(self, code, values=None):
        """Best-effort WhatsApp send through the engine; never blocks the flow.

        ``code`` is the cc.wp.reports code (e.g. 'signup_pending'); variables of
        type *field* are resolved from the partner automatically.
        """
        if "cc.wp.reports" not in self.env:
            _logger.warning(
                "cc_textile_customer_approval: cc.wp.reports model not available — "
                "skipping WhatsApp '%s'. Is cc_textile_whatsapp installed?", code,
            )
            return
        report = self.env["cc.wp.reports"].sudo()._get_report(code)
        if not report:
            _logger.warning(
                "cc_textile_customer_approval: no WhatsApp report found for code '%s' — "
                "skipping. Upgrade cc_textile_whatsapp so the report records load.",
                code,
            )
            return
        for partner in self:
            if not partner._whatsapp_phone():
                _logger.warning(
                    "cc_textile_customer_approval: %s has no WhatsApp number — skipping '%s'. "
                    "Add a phone/mobile to the customer.",
                    partner.display_name, code,
                )
                continue
            try:
                report.send(partner, values=values)
                _logger.info(
                    "cc_textile_customer_approval: queued WhatsApp '%s' for %s to %s",
                    code, partner.display_name, partner._whatsapp_phone(),
                )
            except Exception:  # noqa: BLE001 - notifications must never break the flow
                _logger.exception("cc_textile_customer_approval: WhatsApp '%s' send failed", code)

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
