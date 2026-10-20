import logging

from odoo import Command, _, api, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)

ACCESS_GROUP_XMLIDS = (
    "cc_textile_small_bills.group_small_bills_enabled",
    "cc_textile_agent_commission.group_agent_commission_enabled",
    "cc_textile_purchase_small_bills.group_purchase_small_bills_enabled",
    # CH Books (kachha accounting) carries the small-bill groups, so it must go
    # too; it only exists when cc_textile_ch_accounting is installed.
    "cc_textile_ch_accounting.group_ch_accounts",
)

RELOAD_NOTIFICATION = "cc_textile_access_shortcut/reload"


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def cc_textile_disable_bill_access(self):
        """Remove Small Bills, Agent Commissions and Purchase Small Bills access
        from every user, then make every open backend page reload."""
        if not self.env.user._is_internal():
            raise AccessError(_("Only internal users can use this shortcut."))
        groups = self.env["res.groups"].sudo()
        for xmlid in ACCESS_GROUP_XMLIDS:
            group = self.env.ref(xmlid, raise_if_not_found=False)
            if group:
                groups |= group.sudo()
        removed = groups.user_ids
        groups.write({"user_ids": [Command.clear()]})
        _logger.info(
            "User %s turned off small bills / agent commission access for users %s",
            self.env.uid, removed.ids,
        )
        self.env["bus.bus"]._sendone("broadcast", RELOAD_NOTIFICATION, {})
        return True
