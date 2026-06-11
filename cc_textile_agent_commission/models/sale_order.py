from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    cc_textile_agent_id = fields.Many2one(
        "cc.textile.agent",
        string="Agent",
        copy=False,
        tracking=True,
        help="Sales agent for this order; prefilled from the customer and "
        "saved back to the customer on confirmation.",
    )

    @api.onchange("partner_id")
    def _onchange_partner_id_cc_textile_agent(self):
        for order in self:
            if order.partner_id and not order.cc_textile_agent_id:
                partner = order.partner_id
                order.cc_textile_agent_id = (
                    partner.cc_textile_agent_id
                    or partner.commercial_partner_id.cc_textile_agent_id
                )

    def action_confirm(self):
        res = super().action_confirm()
        for order in self:
            if not order.cc_textile_agent_id:
                continue
            commercial = order.partner_id.commercial_partner_id
            if commercial and commercial.cc_textile_agent_id != order.cc_textile_agent_id:
                commercial.cc_textile_agent_id = order.cc_textile_agent_id
        return res
