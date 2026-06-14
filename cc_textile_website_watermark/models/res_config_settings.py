from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_watermark_enabled = fields.Boolean(
        related="website_id.cc_textile_watermark_enabled",
        readonly=False,
    )
    cc_textile_watermark_mode = fields.Selection(
        related="website_id.cc_textile_watermark_mode",
        readonly=False,
    )
    cc_textile_watermark_shop_size = fields.Selection(
        related="website_id.cc_textile_watermark_shop_size",
        readonly=False,
    )
    cc_textile_watermark_product_size = fields.Selection(
        related="website_id.cc_textile_watermark_product_size",
        readonly=False,
    )
    cc_textile_watermark_opacity = fields.Integer(
        related="website_id.cc_textile_watermark_opacity",
        readonly=False,
    )
    cc_textile_watermark_quality = fields.Integer(
        related="website_id.cc_textile_watermark_quality",
        readonly=False,
    )
