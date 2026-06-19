from datetime import timedelta

from odoo import api, fields, models

# A live session refreshes presence at least once a minute -- backend users via
# the websocket, website customers via the frontend heartbeat controller. Anyone
# whose presence was refreshed within this window counts as currently online.
CC_PRESENCE_TIMEOUT = 70


class ResUsers(models.Model):
    _inherit = "res.users"

    cc_online_status = fields.Selection(
        [("online", "Online"), ("offline", "Offline")],
        string="Login Status",
        compute="_compute_cc_presence",
        search="_search_cc_online_status",
        compute_sudo=True,
    )
    cc_last_seen = fields.Datetime(
        string="Last Seen",
        compute="_compute_cc_presence",
        compute_sudo=True,
    )

    @api.model
    def _cc_presence_threshold(self):
        return fields.Datetime.now() - timedelta(seconds=CC_PRESENCE_TIMEOUT)

    @api.depends("presence_ids.status", "presence_ids.last_poll")
    def _compute_cc_presence(self):
        threshold = self._cc_presence_threshold()
        for user in self:
            presence = user.presence_ids[:1]
            last_poll = presence.last_poll if presence else False
            # Online if the backend websocket reports an open session, or if the
            # heartbeat refreshed presence recently (covers website customers,
            # whose status is never set 'online' so it can't get stuck).
            online = bool(presence) and (
                presence.status == "online" or (last_poll and last_poll >= threshold)
            )
            user.cc_online_status = "online" if online else "offline"
            user.cc_last_seen = last_poll

    def _cc_online_domain(self):
        return [
            "|",
            ("presence_ids.status", "=", "online"),
            ("presence_ids.last_poll", ">=", self._cc_presence_threshold()),
        ]

    def _search_cc_online_status(self, operator, value):
        if operator not in ("=", "!=") or value not in ("online", "offline"):
            return []
        want_online = (operator == "=") == (value == "online")
        if want_online:
            return self._cc_online_domain()
        online_ids = self.sudo().search(self._cc_online_domain()).ids
        return [("id", "not in", online_ids)]
