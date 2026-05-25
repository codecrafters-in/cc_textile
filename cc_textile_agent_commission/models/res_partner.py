from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    cc_textile_agent_id = fields.Many2one(
        "cc.textile.agent",
        string="Agent",
        tracking=True,
        help="Agent responsible for payment follow-up and commission on this customer.",
    )
