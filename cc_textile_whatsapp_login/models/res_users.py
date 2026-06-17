from odoo import models
from odoo.exceptions import AccessDenied


class ResUsers(models.Model):
    _inherit = "res.users"

    def _check_credentials(self, credential, env):
        if credential.get("type") != "cc_textile_whatsapp_otp":
            return super()._check_credentials(credential, env)

        Otp = self.env["cc.textile.whatsapp.login.otp"].sudo()
        otp = Otp.browse(credential.get("otp_id")).exists()
        if (
            not otp
            or otp.state != "verified"
            or otp.user_id.id != self.env.user.id
            or otp.session_key != credential.get("otp_session_key")
            or (self.env.user._is_internal() and not Otp._internal_login_allowed())
        ):
            raise AccessDenied()
        return {
            "uid": self.env.user.id,
            "auth_method": "cc_textile_whatsapp_otp",
            "mfa": "skip",
        }
