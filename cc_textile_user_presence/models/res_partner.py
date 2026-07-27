from datetime import timedelta

from odoo import api, fields, models

from .res_users import CC_PRESENCE_TIMEOUT


class ResPartner(models.Model):
    _inherit = "res.partner"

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
    # Not "Latest Login": that is core res.users.login_date's label, and the
    # delegated partner field would clash with it on res.users (registry warning).
    cc_last_login = fields.Datetime(
        string="Last Portal Login",
        compute="_compute_cc_last_login",
        compute_sudo=True,
        help="When this contact's portal user last logged in (recorded by Odoo "
             "on every successful login, including WhatsApp OTP).",
    )

    @api.depends("user_ids.login_date")
    def _compute_cc_last_login(self):
        for partner in self:
            logins = [seen for seen in partner.user_ids.mapped("login_date") if seen]
            partner.cc_last_login = max(logins) if logins else False

    @api.depends("user_ids.cc_online_status", "user_ids.cc_last_seen")
    def _compute_cc_presence(self):
        for partner in self:
            statuses = partner.user_ids.mapped("cc_online_status")
            last_polls = [seen for seen in partner.user_ids.mapped("cc_last_seen") if seen]
            partner.cc_online_status = "online" if "online" in statuses else "offline"
            partner.cc_last_seen = max(last_polls) if last_polls else False

    def _search_cc_online_status(self, operator, value):
        if operator not in ("=", "!=") or value not in ("online", "offline"):
            return []
        threshold = fields.Datetime.now() - timedelta(seconds=CC_PRESENCE_TIMEOUT)
        online_domain = [
            "|",
            ("user_ids.presence_ids.status", "=", "online"),
            ("user_ids.presence_ids.last_poll", ">=", threshold),
        ]
        want_online = (operator == "=") == (value == "online")
        if want_online:
            return online_domain
        online_ids = self.sudo().search(online_domain).ids
        return [("id", "not in", online_ids)]
