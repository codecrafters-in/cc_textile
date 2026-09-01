import base64
import json
import logging

from odoo import _, http
from odoo.addons.auth_signup.controllers.main import AuthSignupHome
from odoo.addons.portal.controllers.portal import CustomerPortal
from odoo.addons.web.controllers.home import ensure_db
from odoo.http import request
from werkzeug.exceptions import Forbidden

_logger = logging.getLogger(__name__)


def _cc_textile_current_customer_partner():
    if not request.session.uid:
        return None
    request.update_env(user=request.session.uid)
    user = request.env.user
    if user._is_public() or user._is_internal():
        return None
    return user.partner_id.sudo()


def _cc_textile_state_message(partner):
    if not partner.cc_textile_details_submitted:
        return {
            "title": _("Complete Your Business Details"),
            "body": _("Submit your business details so our team can review your shop access."),
            "tone": "info",
        }
    if partner.cc_textile_approval_state == "approved":
        return {
            "title": _("Your Account Is Approved"),
            "body": _("You can access the shop. If you update these details, your account will need approval again."),
            "tone": "success",
        }
    if partner.cc_textile_approval_state == "pending":
        return {
            "title": _("Your Account Is Under Review"),
            "body": _("Your details have been submitted and are waiting for approval."),
            "tone": "info",
        }
    if partner.cc_textile_approval_state == "rejected":
        return {
            "title": _("Your Account Was Rejected"),
            "body": _("If you think this is a mistake, please contact the owner. You can update and resubmit your details."),
            "tone": "warning",
        }
    return {
        "title": _("Your Account Is Blocked"),
        "body": _("If you think this is a mistake, please contact the owner. You can update and resubmit your details."),
        "tone": "danger",
    }


def _cc_textile_truthy(value):
    return str(value).strip().lower() in ("1", "yes", "true", "on")


def _cc_textile_validate_approval_details(partner):
    required = [
        (partner.commercial_company_name or partner.company_name, _("Shop Name")),
        (partner.phone, _("WhatsApp Number")),
        (partner.city, _("City")),
        (partner.state_id, _("State")),
        (partner.cc_textile_business_type, _("Business Type")),
        (partner.cc_textile_interested_product, _("Interested Product")),
    ]
    missing = [label for value, label in required if not value]
    if partner.cc_textile_gst_available and not partner.vat:
        missing.append(_("GST Number"))
    if partner.cc_textile_interested_product == "other" and not partner.cc_textile_interested_product_other:
        missing.append(_("Other Requirement"))
    if missing:
        return _("Please save these account fields first: %s", ", ".join(missing))
    return False


def _cc_textile_validate_approval_form(form_data):
    required = [
        ("company_name", _("Shop Name")),
        ("phone", _("WhatsApp Number")),
        ("city", _("City")),
        ("state_id", _("State")),
        ("cc_textile_business_type", _("Business Type")),
        ("cc_textile_interested_product", _("Interested Product")),
    ]
    missing_fields = [field_name for field_name, _label in required if not form_data.get(field_name)]
    missing_labels = [label for field_name, label in required if not form_data.get(field_name)]
    if _cc_textile_truthy(form_data.get("cc_textile_gst_available")) and not form_data.get("vat"):
        missing_fields.append("vat")
        missing_labels.append(_("GST Number"))
    if form_data.get("cc_textile_interested_product") == "other" and not (
        form_data.get("cc_textile_interested_product_other") or ""
    ).strip():
        missing_fields.append("cc_textile_interested_product_other")
        missing_labels.append(_("Other Requirement"))
    if missing_labels:
        return missing_fields, _("Please fill before submitting for approval: %s", ", ".join(missing_labels))
    return [], False


def _cc_textile_standard_details_snapshot(partner):
    return {
        "name": partner.name,
        "email": partner.email,
        "phone": partner.phone,
        "company_name": partner.commercial_company_name or partner.company_name,
        "vat": partner.vat,
        "street": partner.street,
        "street2": partner.street2,
        "city": partner.city,
        "state_id": partner.state_id.id,
        "country_id": partner.country_id.id,
        "zip": partner.zip,
        "business_type": partner.cc_textile_business_type or False,
        "gst_available": partner.cc_textile_gst_available,
        "interested_product": partner.cc_textile_interested_product or False,
        "interested_product_other": partner.cc_textile_interested_product_other or False,
    }


def _cc_textile_submitted_details_snapshot(form_data):
    def _int_or_false(value):
        return int(value) if value and str(value).isdigit() else False

    return {
        "name": (form_data.get("name") or "").strip() or False,
        "email": (form_data.get("email") or "").strip() or False,
        "phone": (form_data.get("phone") or "").strip() or False,
        "company_name": (form_data.get("company_name") or "").strip() or False,
        "vat": (form_data.get("vat") or "").strip() or False,
        "street": (form_data.get("street") or "").strip() or False,
        "street2": (form_data.get("street2") or "").strip() or False,
        "city": (form_data.get("city") or "").strip() or False,
        "state_id": _int_or_false(form_data.get("state_id")),
        "country_id": _int_or_false(form_data.get("country_id")),
        "zip": (form_data.get("zip") or form_data.get("zipcode") or "").strip() or False,
        "business_type": (form_data.get("cc_textile_business_type") or "").strip() or False,
        "gst_available": _cc_textile_truthy(form_data.get("cc_textile_gst_available")),
        "interested_product": (form_data.get("cc_textile_interested_product") or "").strip() or False,
        "interested_product_other": (form_data.get("cc_textile_interested_product_other") or "").strip() or False,
    }


def _cc_textile_apply_business_fields(partner, form_data):
    """Persist the B2B lead-qualification fields the parent address flow ignores.

    These fields are intentionally kept out of ``_get_frontend_writable_fields``
    so customers cannot set them through the generic address endpoint; we write
    them here under sudo from validated form values.
    """
    interested_product = (form_data.get("cc_textile_interested_product") or "").strip() or False
    gst_available = _cc_textile_truthy(form_data.get("cc_textile_gst_available"))
    vals = {
        "cc_textile_business_type": (form_data.get("cc_textile_business_type") or "").strip() or False,
        "cc_textile_interested_product": interested_product,
        "cc_textile_gst_available": gst_available,
        "cc_textile_interested_product_other": (
            (form_data.get("cc_textile_interested_product_other") or "").strip() or False
            if interested_product == "other"
            else False
        ),
    }
    if not gst_available:
        vals["vat"] = False
    # The business card is stored on ``cc_textile_business_card`` (defined by
    # cc_textile_tablet_sales, which depends on this module — so we cannot depend
    # back on it). Write it only when that field is actually present.
    files = getattr(request.httprequest, "files", None)
    upload = files.get("cc_textile_business_card") if files else None
    if upload and upload.filename and "cc_textile_business_card" in partner._fields:
        vals["cc_textile_business_card"] = base64.b64encode(upload.read())
        if "cc_textile_business_card_filename" in partner._fields:
            vals["cc_textile_business_card_filename"] = upload.filename
    partner.write(vals)
    # Auto-map the Customer Type from the declared business type (pre-fill only;
    # a reviewer's explicit choice is never overwritten).
    if not partner.cc_textile_customer_type_id:
        customer_type = partner._cc_textile_customer_type_from_business_type()
        if customer_type:
            partner.cc_textile_customer_type_id = customer_type


class CCTextileAuthSignupHome(AuthSignupHome):
    def _cc_textile_requested_shop_url(self):
        """The shop URL a logged-out visitor was bounced here from, if any.

        Only ``/shop`` targets are honoured -- the gate in ``ir.http`` is the
        only thing that sets this -- so an untrusted ``redirect`` cannot send a
        freshly logged-in customer somewhere else. The WhatsApp OTP login
        already returns visitors to their requested page; this keeps the
        password login consistent with it.
        """
        target = request.params.get("redirect") or ""
        if target.startswith("/shop") and not target.startswith("//"):
            return target
        return ""

    def _cc_textile_redirect_if_needed(self, response=None):
        partner = _cc_textile_current_customer_partner()
        if not partner:
            return response
        if partner.cc_textile_is_approved_for_shop():
            # Approved customers don't need the account page anymore; send them
            # straight to the shop home instead of the profile/details page --
            # unless they came in from a shop link, which is where they meant
            # to go in the first place.
            return request.redirect(self._cc_textile_requested_shop_url() or "/")
        if request.httprequest.path in ("/my", "/my/home", "/my/account"):
            return response
        return request.redirect("/my/account")

    @http.route()
    def web_login(self, redirect=None, **kw):
        ensure_db()
        response = super().web_login(redirect=redirect, **kw)
        return self._cc_textile_redirect_if_needed(response)

    @http.route()
    def web_auth_signup(self, *args, **kw):
        response = super().web_auth_signup(*args, **kw)
        return self._cc_textile_redirect_if_needed(response)


class CCTextileCustomerPortal(CustomerPortal):
    # This module is B2B-only: every portal user is an approval customer who logs
    # in via WhatsApp OTP and may have no email. Relax the core mandatory-field
    # set so Email/Street/Zip/Country are optional while WhatsApp number (phone),
    # name, city and state stay required.
    def _get_mandatory_address_fields(self, country_sudo):
        return {"city", "state_id"}

    def _get_mandatory_billing_address_fields(self, country_sudo):
        return {"name", "phone"} | self._get_mandatory_address_fields(country_sudo)

    def _get_mandatory_delivery_address_fields(self, country_sudo):
        return {"name", "phone"} | self._get_mandatory_address_fields(country_sudo)

    def _prepare_my_account_rendering_values(self, **kwargs):
        values = super()._prepare_my_account_rendering_values(**kwargs)
        values.update({
            "cc_textile_b2b_partner": False,
            "cc_textile_b2b_message": {"title": "", "body": "", "tone": "info"},
            "cc_textile_b2b_submitted": False,
            "cc_textile_b2b_locked": False,
        })
        partner = _cc_textile_current_customer_partner()
        if not partner:
            return values

        values.update({
            "cc_textile_b2b_partner": partner,
            "cc_textile_b2b_message": _cc_textile_state_message(partner),
            "cc_textile_b2b_submitted": request.httprequest.args.get("cc_b2b_submitted") == "1",
            "cc_textile_b2b_locked": partner.cc_textile_is_locked_for_edit(),
        })
        return values

    @http.route()
    def portal_address_submit(self, partner_id=None, **form_data):
        partner = _cc_textile_current_customer_partner()
        is_approval_submit = partner and form_data.get("cc_textile_approval_submit") == "1"
        # Email is optional on this B2B form (WhatsApp customers may have none). Keep
        # any email the customer already has instead of wiping it when left blank.
        if is_approval_submit and partner.email and not (form_data.get("email") or "").strip():
            form_data["email"] = partner.email
        before = _cc_textile_standard_details_snapshot(partner) if partner else {}
        _logger.info(
            "CC Textile approval submit received: partner=%s is_approval_submit=%s fields=%s",
            partner.id if partner else None,
            bool(is_approval_submit),
            sorted(form_data.keys()),
        )

        if is_approval_submit and partner.cc_textile_is_locked_for_edit():
            _logger.info(
                "CC Textile approval submit blocked: partner=%s is locked (state=%s)",
                partner.id, partner.cc_textile_approval_state,
            )
            return json.dumps({
                "invalid_fields": [],
                "messages": [str(_(
                    "Your details are under review and can't be changed until your account is approved."
                ))],
            })

        if is_approval_submit:
            invalid_fields, error = _cc_textile_validate_approval_form(form_data)
            if error:
                _logger.info(
                    "CC Textile approval submit blocked by validation: partner=%s missing=%s",
                    partner.id,
                    invalid_fields,
                )
                return json.dumps({
                    "invalid_fields": invalid_fields,
                    "messages": [str(error)],
                })

        partner_sudo = request.env["res.partner"].with_context(show_address=1).sudo().browse(
            partner_id and int(partner_id)
        )
        if partner_sudo and not partner_sudo._can_be_edited_by_current_customer():
            raise Forbidden()

        updated_partner, feedback = self._create_or_update_address(partner_sudo, **form_data)
        if not is_approval_submit:
            return json.dumps(feedback)

        if not feedback.get("redirectUrl"):
            _logger.info("CC Textile approval submit base portal validation failed: partner=%s feedback=%s", partner.id, feedback)
            return json.dumps(feedback)

        submitted = _cc_textile_submitted_details_snapshot(form_data)
        approval_partner = updated_partner or partner
        approval_partner.invalidate_recordset()
        _cc_textile_apply_business_fields(approval_partner, form_data)
        error = _cc_textile_validate_approval_details(approval_partner)
        if error:
            _logger.info("CC Textile approval submit post-save validation failed: partner=%s error=%s", approval_partner.id, error)
            return json.dumps({
                "invalid_fields": [],
                "messages": [str(error)],
            })

        is_resubmission = approval_partner.cc_textile_details_submitted
        should_request_review = (
            not is_resubmission
            or before != submitted
            or approval_partner.cc_textile_approval_state in ("rejected", "blocked")
        )
        write_values = {
            "cc_textile_details_submitted": True,
        }
        if should_request_review:
            write_values["cc_textile_approval_state"] = "pending"
        approval_partner.write(write_values)
        _logger.info(
            "CC Textile approval submit saved: partner=%s submitted=True state=%s notify=%s",
            approval_partner.id,
            write_values.get("cc_textile_approval_state", approval_partner.cc_textile_approval_state),
            should_request_review,
        )
        if should_request_review:
            approval_partner._cc_textile_notify_reviewers(is_resubmission=is_resubmission)
            # WhatsApp the customer that their request was received and is under review.
            approval_partner._cc_textile_send_whatsapp("signup_pending")
        return json.dumps({"redirectUrl": "/my"})
