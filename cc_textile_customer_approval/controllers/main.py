from odoo import _, http
from odoo.addons.auth_signup.controllers.main import AuthSignupHome
from odoo.addons.web.controllers.home import ensure_db
from odoo.http import request


class CCTextileAuthSignupHome(AuthSignupHome):
    def _cc_textile_redirect_if_needed(self, response=None):
        if not request.session.uid:
            return response
        request.update_env(user=request.session.uid)
        user = request.env.user
        if user._is_public() or user._is_internal():
            return response
        partner = user.partner_id
        if partner.cc_textile_is_approved_for_shop():
            return response
        path = request.httprequest.path
        if path == "/b2b/details":
            return response
        return request.redirect("/b2b/details")

    @http.route()
    def web_login(self, redirect=None, **kw):
        ensure_db()
        response = super().web_login(redirect=redirect, **kw)
        return self._cc_textile_redirect_if_needed(response)

    @http.route()
    def web_auth_signup(self, *args, **kw):
        response = super().web_auth_signup(*args, **kw)
        return self._cc_textile_redirect_if_needed(response)


class CCTextileCustomerApproval(http.Controller):
    def _current_customer_partner(self):
        partner = request.env.user.partner_id.sudo()
        if request.env.user._is_public():
            return None
        return partner

    def _state_message(self, partner):
        if not partner.cc_textile_details_submitted:
            return {
                "title": _("Complete Your Business Details"),
                "body": _("Please submit your business details so our team can review your shop access."),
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
                "body": _("If you think this is a mistake, please contact the owner. You can also update and resubmit your details."),
                "tone": "warning",
            }
        return {
            "title": _("Your Account Is Blocked"),
            "body": _("If you think this is a mistake, please contact the owner. You can also update and resubmit your details."),
            "tone": "danger",
        }

    def _details_values_from_post(self, post):
        state = request.env["res.country.state"].sudo().browse(int(post.get("state_id") or 0)).exists()
        values = {
            "cc_textile_business_type": post.get("business_type") or False,
            "cc_textile_shop_name": (post.get("shop_name") or "").strip(),
            "cc_textile_mobile": (post.get("mobile") or "").strip(),
            "phone": (post.get("mobile") or "").strip(),
            "cc_textile_gst_number": (post.get("gst_number") or "").strip(),
            "street": (post.get("street") or "").strip(),
            "city": (post.get("city") or "").strip(),
            "state_id": state.id or False,
            "country_id": state.country_id.id if state else False,
            "zip": (post.get("pincode") or "").strip(),
            "cc_textile_pincode": (post.get("pincode") or "").strip(),
        }
        return values

    def _validate_details(self, values):
        required = [
            ("cc_textile_business_type", _("Business Type")),
            ("cc_textile_shop_name", _("Shop / Company Name")),
            ("phone", _("Mobile")),
            ("cc_textile_gst_number", _("GST Number")),
            ("street", _("Address")),
            ("city", _("City")),
            ("state_id", _("State")),
            ("zip", _("Pincode")),
        ]
        missing = [label for key, label in required if not values.get(key)]
        if missing:
            return _("Please fill: %s", ", ".join(missing))
        return False

    @http.route("/b2b/details", type="http", auth="user", website=True, sitemap=False, methods=["GET", "POST"], csrf=True)
    def b2b_details(self, **post):
        partner = self._current_customer_partner()
        if not partner:
            return request.redirect("/web/login?redirect=/b2b/details")
        if request.env.user._is_internal():
            return request.redirect("/web")

        show_form = not partner.cc_textile_details_submitted or post.get("edit") == "1"
        error = False
        submitted = False

        if request.httprequest.method == "POST":
            values = self._details_values_from_post(post)
            error = self._validate_details(values)
            show_form = True
            if not error:
                is_resubmission = partner.cc_textile_details_submitted
                values.update({
                    "cc_textile_details_submitted": True,
                    "cc_textile_approval_state": "pending",
                })
                partner.write(values)
                partner._cc_textile_notify_reviewers(is_resubmission=is_resubmission)
                submitted = True
                show_form = False

        states = request.env["res.country.state"].sudo().search([], order="country_id, name")
        values = {
            "partner": partner,
            "states": states,
            "state_message": self._state_message(partner),
            "show_form": show_form,
            "error": error,
            "submitted": submitted,
            "post": post,
        }
        return request.render("cc_textile_customer_approval.b2b_details", values)
