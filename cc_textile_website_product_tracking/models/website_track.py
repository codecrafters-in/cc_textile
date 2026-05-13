from odoo import fields, models


class WebsiteTrack(models.Model):
    _inherit = "website.track"

    partner_id = fields.Many2one(
        comodel_name="res.partner",
        related="visitor_id.partner_id",
        string="Customer",
        store=True,
        readonly=True,
        index=True,
    )
    product_tmpl_id = fields.Many2one(
        comodel_name="product.template",
        related="product_id.product_tmpl_id",
        string="Product Template",
        store=True,
        readonly=True,
        index=True,
    )
