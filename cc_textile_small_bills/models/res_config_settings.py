from odoo import _, api, models
from odoo.exceptions import UserError


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    @api.model
    def _cc_textile_small_bills_enabled(self):
        group = self.env.ref("cc_textile_small_bills.group_small_bills_enabled", raise_if_not_found=False)
        if not group:
            return False
        self.env.cr.execute(
            """
            SELECT 1
              FROM res_groups_users_rel
             WHERE gid = %s
               AND uid = %s
             LIMIT 1
            """,
            (group.id, self.env.uid),
        )
        return bool(self.env.cr.fetchone())

    @api.model
    def _cc_textile_ensure_small_bills_enabled(self):
        if not self._cc_textile_small_bills_enabled():
            raise UserError(_("Enable the Small Bills Register access right on your user before using small bills."))
