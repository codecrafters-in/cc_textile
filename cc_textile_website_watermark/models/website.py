from odoo import fields, models
from odoo.http import request

from .watermark_label import cc_textile_watermark_labels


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

    def cc_textile_dod_watermark_label(self, record):
        """Return {text, short, opacity} for a CSS watermark overlay on a product card
        whose image is rendered as a CSS background (e.g. the Design-of-the-Day
        snippet), or {} when no watermark should be shown. Safe to call from any
        template via hasattr() so the theme stays decoupled from this module.
        """
        self.ensure_one()
        if not self.cc_textile_watermark_enabled or self.cc_textile_watermark_mode != "style":
            return {}
        if not request or request.env.user._is_public() or not record:
            return {}
        partner = request.env.user.partner_id
        if not partner:
            return {}
        template = record
        if record._name in ("product.product", "product.image"):
            template = record.product_tmpl_id
        # Same label as the <img> path: see _cc_watermark_labels() and
        # watermark_label.py.
        text, short = cc_textile_watermark_labels(partner.id, template.name)
        opacity = max(10, min(100, self.cc_textile_watermark_opacity or 52))
        return {"text": text, "short": short, "opacity": opacity}
