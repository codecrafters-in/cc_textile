from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    cc_textile_is_website_agent = fields.Boolean(
        string="Website Agent",
        tracking=True,
        help="If enabled, this partner can browse the website shop but all prices are hidden.",
    )
