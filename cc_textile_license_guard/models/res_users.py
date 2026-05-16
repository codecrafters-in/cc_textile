from odoo import api, models


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        self.env["cc.textile.license.guard"]._check_user_limit()
        return users

    def write(self, vals):
        result = super().write(vals)
        if {"active", "group_ids"} & set(vals):
            self.env["cc.textile.license.guard"]._check_user_limit()
        return result
