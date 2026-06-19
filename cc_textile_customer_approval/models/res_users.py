from odoo import _, models
from odoo.exceptions import AccessDenied


class ResUsers(models.Model):
    _inherit = "res.users"

    def _check_credentials(self, credential, env):
        """Block login for customers whose B2B account is blocked.

        Runs for every login path (password and the WhatsApp OTP credential),
        since both go through ``_check_credentials``. The credentials are
        validated first, then a blocked customer is refused with a clear
        message instead of being let in.
        """
        result = super()._check_credentials(credential, env)
        self._cc_textile_assert_not_blocked()
        return result

    def _cc_textile_assert_not_blocked(self):
        for user in self:
            # Only customer (portal/public) accounts can be blocked; never lock
            # out internal staff.
            if not user.share:
                continue
            partner = user.partner_id
            blocked_states = {
                partner.cc_textile_approval_state,
                partner.commercial_partner_id.cc_textile_approval_state,
            }
            if "blocked" in blocked_states:
                raise AccessDenied(_(
                    "Your account has been flagged by the system. Please contact us directly to continue."
                ))
