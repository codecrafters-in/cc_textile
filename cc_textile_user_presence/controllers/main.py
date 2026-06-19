from odoo import fields, http
from odoo.http import request


class CCTextileUserPresence(http.Controller):
    @http.route(
        "/cc_textile/presence/ping",
        type="jsonrpc",
        auth="user",
        website=True,
        sitemap=False,
    )
    def presence_ping(self):
        """Refresh the current website customer's presence heartbeat.

        Website/portal pages don't run Odoo's websocket presence sender, so a
        logged-in customer would never appear online. We bump ``last_poll`` on
        their ``mail.presence`` record. ``status`` is left untouched (default
        'offline') so it can never get stuck 'online' after they leave -- the
        freshness of ``last_poll`` is what marks them online.
        """
        user = request.env.user
        if user._is_public():
            return False
        now = fields.Datetime.now()
        presence = user.sudo().presence_ids[:1]
        if presence:
            presence.write({"last_poll": now, "last_presence": now})
        else:
            request.env["mail.presence"].sudo().create({
                "user_id": user.id,
                "last_poll": now,
                "last_presence": now,
                "status": "offline",
            })
        return True
