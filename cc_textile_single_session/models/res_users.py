import secrets

from odoo import SUPERUSER_ID, fields, models
from odoo.http import STORED_SESSION_BYTES, request

# Session key holding the user id whose login still waits for its second
# factor; the other sessions are only ended once that login really completes.
PENDING_SESSION_KEY = "cc_single_session_pending_uid"


class ResUsers(models.Model):
    _inherit = "res.users"

    cc_session_key = fields.Char(copy=False, readonly=True, groups="base.group_system")

    def _get_session_token_fields(self):
        # Part of the session token: changing the key invalidates every session
        # that was issued before. A NULL key is ignored by the token hash, so
        # installing the module does not log anyone out.
        return super()._get_session_token_fields() | {"cc_session_key"}

    def authenticate(self, credential, user_agent_env):
        auth_info = super().authenticate(credential, user_agent_env)
        # Only browser logins create a session. XML-RPC / API logins pass
        # interactive=False and must not kick the user's browser sessions.
        if not (user_agent_env or {}).get("interactive") or not request:
            return auth_info
        request.session.pop(PENDING_SESSION_KEY, None)
        user = self.browse(auth_info["uid"])
        # Same condition as http.Session.authenticate: without 2FA the session
        # is finalized right away, otherwise the TOTP controller finalizes it.
        if auth_info.get("mfa") == "skip" or not user._mfa_url():
            user._cc_single_session_start()
        else:
            request.session[PENDING_SESSION_KEY] = user.id
        return auth_info

    def _cc_single_session_start(self):
        """End every other session of this user.

        Must run in the request that logs the user in, before the new session
        token is computed (or recompute it afterwards, see the TOTP controller).
        """
        self.ensure_one()
        self.sudo().write({"cc_session_key": secrets.token_urlsafe(32)})
        # The session token is computed with raw SQL, so the key must be in the DB.
        self.env.flush_all()

        current = request.session.sid[:STORED_SESSION_BYTES] if request else None
        devices = self.env["res.device"].with_user(SUPERUSER_ID).sudo().search([
            ("user_id", "=", self.id),
            ("revoked", "=", False),
            ("session_identifier", "!=", current),
        ])
        devices._revoke()
