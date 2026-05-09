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


def _cc_textile_validate_approval_details(partner, business_type):
    required = [
        (business_type, _("Business Type")),
        (partner.commercial_company_name or partner.company_name, _("Company Name")),
        (partner.phone, _("Phone")),
        (partner.vat, _("GST Number")),
        (partner.street, _("Street and Number")),
        (partner.city, _("City")),
        (partner.state_id, _("State")),
        (partner.zip, _("Zip Code")),
    ]
    missing = [label for value, label in required if not value]
    if missing:
        return _("Please save these standard account fields first: %s", ", ".join(missing))
    return False


def _cc_textile_validate_approval_form(form_data):
    required = [
        ("cc_textile_business_type", _("Business Type")),
        ("company_name", _("Company Name")),
        ("phone", _("Phone")),
        ("vat", _("GST Number")),
        ("street", _("Street and Number")),
        ("city", _("City")),
        ("state_id", _("State")),
        ("zip", _("Zip Code")),
    ]
    missing_fields = [field_name for field_name, _label in required if not form_data.get(field_name)]
    missing_labels = [label for field_name, label in required if not form_data.get(field_name)]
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
        "cc_textile_business_type": partner.cc_textile_business_type,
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
        "cc_textile_business_type": form_data.get("cc_textile_business_type") or False,
    }


class CCTextileAuthSignupHome(AuthSignupHome):
    def _cc_textile_redirect_if_needed(self, response=None):
        partner = _cc_textile_current_customer_partner()
        if not partner or partner.cc_textile_is_approved_for_shop():
            return response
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
    def _prepare_my_account_rendering_values(self, **kwargs):
        values = super()._prepare_my_account_rendering_values(**kwargs)
        values.update({
            "cc_textile_b2b_partner": False,
            "cc_textile_b2b_message": {"title": "", "body": "", "tone": "info"},
            "cc_textile_b2b_submitted": False,
            "cc_textile_b2b_selection": {},
        })
        partner = _cc_textile_current_customer_partner()
        if not partner:
            return values

        values.update({
            "cc_textile_b2b_partner": partner,
            "cc_textile_b2b_message": _cc_textile_state_message(partner),
            "cc_textile_b2b_submitted": request.httprequest.args.get("cc_b2b_submitted") == "1",
            "cc_textile_b2b_selection": dict(partner._fields["cc_textile_business_type"].selection),
        })
        return values

    @http.route()
    def portal_address_submit(self, partner_id=None, **form_data):
        partner = _cc_textile_current_customer_partner()
        is_approval_submit = partner and "cc_textile_business_type" in form_data
        before = _cc_textile_standard_details_snapshot(partner) if partner else {}
        _logger.info(
            "CC Textile approval submit received: partner=%s is_approval_submit=%s fields=%s",
            partner.id if partner else None,
            bool(is_approval_submit),
            sorted(form_data.keys()),
        )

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

        business_type = form_data.get("cc_textile_business_type")
        submitted = _cc_textile_submitted_details_snapshot(form_data)
        approval_partner = updated_partner or partner
        approval_partner.invalidate_recordset()
        error = _cc_textile_validate_approval_details(approval_partner, business_type)
        if error:
            _logger.info("CC Textile approval submit post-save validation failed: partner=%s error=%s", approval_partner.id, error)
            return json.dumps({
                "invalid_fields": ["cc_textile_business_type"],
                "messages": [str(error)],
            })

        is_resubmission = approval_partner.cc_textile_details_submitted
        should_request_review = (
            not is_resubmission
            or before != submitted
            or approval_partner.cc_textile_approval_state in ("rejected", "blocked")
        )
        write_values = {
            "cc_textile_business_type": business_type,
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
        return json.dumps({"redirectUrl": "/my/account?cc_b2b_submitted=1"})
