import logging

from odoo import _, api, models
from odoo.exceptions import AccessDenied, UserError

_logger = logging.getLogger(__name__)


class MobileShopGeoError(UserError):
    """A sign-in refused because of where the phone is.

    Carries what the controller needs to log the attempt *after* rolling the
    login transaction back, and the code the app shows its blocking screen for.
    """

    def __init__(self, evaluation, partner=None, phone=None):
        super().__init__(evaluation.get("message") or _("Location check failed."))
        self.evaluation = evaluation
        self.code = evaluation.get("code") or "geo_required"
        self.partner_id = partner.id if partner else False
        self.phone = phone


class CCTextileWhatsAppLoginOtp(models.Model):
    """Customer sign-in for the Fabtoryx app on top of the website WhatsApp OTP.

    ``cc_textile_whatsapp_login`` already knows how to classify a number, send
    the code through Interakt, verify it and auto-create the portal user. The
    app reuses all of that and adds two things the website does not need: a
    location check against the customer's geo fence, and a device session
    token instead of a browser cookie.
    """

    _inherit = "cc.textile.whatsapp.login.otp"

    @api.model
    def _mobile_dev_code(self):
        code = str(self.env["ir.config_parameter"].sudo().get_param(
            "cc_textile_mobile_shop.dev_fixed_code", ""
        ) or "").strip()
        return code if code.isdigit() and 4 <= len(code) <= 8 else False

    def _send_interakt_message(self, code):
        if self.env.context.get("cc_textile_mobile_skip_send"):
            return False
        return super()._send_interakt_message(code)

    @api.model
    def _mobile_check_geo(self, partner, geo, phone=None):
        evaluation = self.env["cc.textile.geo.fence"]._evaluate_partner_location(partner, geo)
        if not evaluation["ok"]:
            raise MobileShopGeoError(evaluation, partner=partner, phone=phone)
        return evaluation

    @api.model
    def mobile_send_otp(self, phone, purpose="login", name=None, geo=None):
        phone_e164 = self.normalize_phone(phone)
        if not phone_e164:
            raise UserError(_("Enter a valid WhatsApp number."))
        if purpose != "signup":
            # Refuse before spending a WhatsApp message when the number already
            # belongs to a fenced customer who is outside their state.
            partners = self._find_login_partners(phone_e164)
            if len(partners) == 1:
                self._mobile_check_geo(partners, geo, phone=phone_e164)
        dev_code = self._mobile_dev_code()
        otp = self.with_context(cc_textile_mobile_skip_send=bool(dev_code)).create_and_send(
            phone, purpose=purpose, name=name,
        )
        token = otp.get_public_token()
        if dev_code:
            otp.write({"code_hash": self._hash_value(f"{otp.phone_e164}:{dev_code}")})
            _logger.warning(
                "cc_textile_mobile_shop: dev_fixed_code is set — OTP send skipped for %s. "
                "Do not use in production.", otp.masked_phone,
            )
        return {"ok": True, "token": token, "masked": otp.masked_phone}

    @api.model
    def mobile_verify_otp(self, token, code, device=None, geo=None, ip=None):
        otp, user = self.verify_for_login(token, str(code or "").strip())
        if user._is_internal():
            raise AccessDenied(_("This number belongs to a staff account. Use the staff sign-in."))
        evaluation = self._mobile_check_geo(user.partner_id, geo, phone=otp.phone_e164)
        session, raw_token = self.env["cc.textile.mobile.session"]._issue(
            user, device=device, geo_result=evaluation, ip=ip,
        )
        self.env["cc.textile.mobile.event"]._log(
            "login", session=session, geo_result=evaluation, phone=otp.phone_e164,
        )
        _logger.info("cc_textile_mobile_shop: customer %s (#%s) signed in", user.login, user.id)
        return {
            "ok": True,
            "token": raw_token,
            "uid": user.id,
            "partner_id": user.partner_id.id,
            "name": user.partner_id.name,
            "phone": otp.phone_e164,
        }
