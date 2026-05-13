from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_visibility_country_id = fields.Many2one(
        "res.country",
        string="Textile Visibility Country",
        config_parameter="cc_textile_b2b_product_visibility.visibility_country_id",
        default=lambda self: self.env.ref("base.in", raise_if_not_found=False),
        help="States available on textile product visibility fields are limited to this country.",
    )
