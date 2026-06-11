from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    is_transport = fields.Boolean(string="Transport Partner", default=False)
    cc_textile_last_transport_id = fields.Many2one(
        "res.partner",
        string="Last Transport Partner",
        domain="[('is_transport', '=', True)]",
        help="Last transport partner used on this customer's orders; "
        "prefilled on the next order.",
    )
    cc_textile_alt_phone = fields.Char(string="Alternative Contact Number")
    cc_textile_business_card = fields.Binary(string="Business Card", attachment=True)
    cc_textile_business_card_filename = fields.Char(string="Business Card Filename")
