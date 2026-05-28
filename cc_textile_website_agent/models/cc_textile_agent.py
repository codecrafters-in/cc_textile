from odoo import api, models


class CcTextileAgent(models.Model):
    _inherit = "cc.textile.agent"

    @api.model_create_multi
    def create(self, vals_list):
        agents = super().create(vals_list)
        agents.mapped("partner_id").filtered(
            lambda p: not p.cc_textile_is_website_agent
        ).write({"cc_textile_is_website_agent": True})
        return agents

    def write(self, vals):
        res = super().write(vals)
        if "partner_id" in vals:
            partner = self.env["res.partner"].browse(vals["partner_id"])
            if not partner.cc_textile_is_website_agent:
                partner.write({"cc_textile_is_website_agent": True})
        return res
