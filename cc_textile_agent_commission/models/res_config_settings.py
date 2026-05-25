from odoo import _, models
from odoo.exceptions import UserError


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    def _cc_textile_agent_commissions_enabled(self):
        return self.env.user.has_group("cc_textile_agent_commission.group_agent_commission_enabled")

    def _cc_textile_ensure_agent_commissions_enabled(self):
        if not self._cc_textile_agent_commissions_enabled():
            raise UserError(_("Enable the Agent Commissions access right on your user before managing agent commissions."))
        return True
