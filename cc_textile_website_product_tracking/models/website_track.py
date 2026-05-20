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
    cc_textile_time_spent_hours = fields.Float(
        string="Time Spent",
        readonly=True,
        aggregator="sum",
    )
    cc_textile_open_count = fields.Integer(
        string="Opens",
        readonly=True,
        aggregator="sum",
    )
