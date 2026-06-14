from odoo import fields, models


class Website(models.Model):
    _inherit = "website"

    cc_textile_watermark_enabled = fields.Boolean(
        string="Textile Website Watermark",
        default=True,
        help="Show logged-in customer specific watermarks on shop and product images.",
    )
    cc_textile_watermark_mode = fields.Selection(
        selection=[("style", "CSS Style (faster)"), ("image", "Image (baked in)")],
        string="Watermark Mode",
        default="style",
        required=True,
        help=(
            "CSS Style: overlay the watermark with CSS on the page (no server-side "
            "image processing, much faster, images served from the normal cached "
            "path). Image: bake the watermark into the image bytes server-side "
            "(heavier, but the downloaded file itself carries the watermark)."
        ),
    )
    cc_textile_watermark_shop_size = fields.Selection(
        selection=[("256", "256 px"), ("512", "512 px"), ("768", "768 px")],
        string="Shop Watermark Image Size",
        default="512",
        required=True,
        help="Maximum image dimension used for product tiles. Smaller values load faster.",
    )
    cc_textile_watermark_product_size = fields.Selection(
        selection=[("768", "768 px"), ("1024", "1024 px"), ("1280", "1280 px")],
        string="Product Watermark Image Size",
        default="1024",
        required=True,
        help="Maximum image dimension used on product detail pages.",
    )
    cc_textile_watermark_opacity = fields.Integer(
        string="Watermark Opacity",
        default=52,
        help="Watermark opacity from 10 to 100. Lower values are lighter.",
    )
    cc_textile_watermark_quality = fields.Integer(
        string="Watermarked Image Quality",
        default=78,
        help="Image quality from 40 to 95. Lower values load faster.",
    )
