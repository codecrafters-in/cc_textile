from odoo import fields, models


class Website(models.Model):
    _inherit = "website"

    cc_textile_min_order_amount = fields.Float(
        string="Minimum Order Amount",
        digits="Product Price",
        help="Website orders below this total cannot be placed. Set 0 for no minimum.",
    )
