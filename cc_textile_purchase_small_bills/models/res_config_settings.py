from odoo import _, api, models
from odoo.exceptions import UserError


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    @api.model
    def _cc_textile_purchase_small_bills_enabled(self):
        group = self.env.ref(
            "cc_textile_purchase_small_bills.group_purchase_small_bills_enabled",
            raise_if_not_found=False,
        )
        if not group:
            return False
        self.env.cr.execute(
            """
            WITH RECURSIVE user_groups(gid) AS (
                SELECT gid FROM res_groups_users_rel WHERE uid = %s
                 UNION
                SELECT rel.hid
                  FROM res_groups_implied_rel rel
                  JOIN user_groups ug ON ug.gid = rel.gid
            )
            SELECT 1 FROM user_groups WHERE gid = %s LIMIT 1
            """,
            (self.env.uid, group.id),
        )
        return bool(self.env.cr.fetchone())

    @api.model
    def _cc_textile_ensure_purchase_small_bills_enabled(self):
        if not self._cc_textile_purchase_small_bills_enabled():
            raise UserError(_("Enable the Purchase Small Bills Register access right on your user before using purchase small bills."))
