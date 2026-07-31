import hashlib
from markupsafe import Markup
from werkzeug.urls import url_quote

from odoo import fields, models
from odoo.http import request


class CCTextileWatermarkQWebFieldImage(models.AbstractModel):
    _name = "ir.qweb.field.cc_textile_watermark_image"
    _inherit = "ir.qweb.field.image"
    _description = "CC Textile Watermarked Image Field"

    def _cc_website(self):
        if request and getattr(request, "website", None):
            return request.website
        return self.env["website"].browse()

    def _cc_watermark_mode(self):
        website = self._cc_website()
        return website.cc_textile_watermark_mode if website else "image"

    def _cc_product_name(self, record):
        # Always use the product *template* name, never the image's own file name.
        template = record
        if record._name == "product.image":
            template = record.product_tmpl_id or record.product_variant_id.product_tmpl_id
        elif record._name == "product.product":
            template = record.product_tmpl_id
        name = template.name if template else getattr(record, "name", "")
        return " ".join((name or "").split())

    def _cc_watermark_labels(self, record):
        # CSS overlay label: partner id first, then the product name (no partner
        # name). The id leads so the traceable part survives even when the box is
        # too small for the whole label; `short` is that id-only fallback.
        if not request or request.env.user._is_public():
            return "", ""
        partner = request.env.user.partner_id
        if not partner:
            return "", ""
        short = "#%s" % partner.id
        product_name = self._cc_product_name(record)
        return ("%s · %s" % (short, product_name) if product_name else short), short

    def _cc_watermark_text(self, record):
        return self._cc_watermark_labels(record)[0]

    def record_to_html(self, record, field_name, options):
        options = dict(options)
        options["class"] = " ".join(
            class_name
            for class_name in (
                options.get("class"),
                "cc_textile_watermark_protected",
            )
            if class_name
        )

        if self._cc_watermark_mode() != "style":
            return super().record_to_html(record, field_name, options)

        # CSS Style mode: serve the normal (cached) image and let the frontend
        # paint a tiled text overlay. Carry the label + opacity on the <img> so
        # download_friction.js can build the overlay without another request.
        options["class"] += " cc_textile_watermark_css"
        html = super().record_to_html(record, field_name, options)
        text, short = self._cc_watermark_labels(record)
        if not text:
            return html
        website = self._cc_website()
        opacity = max(10, min(100, (website and website.cc_textile_watermark_opacity) or 52))
        attrs = Markup(
            ' data-cc-wm-text="%s" data-cc-wm-short="%s" data-cc-wm-opacity="%s"'
        ) % (text, short, opacity)
        return html.replace(Markup("<img"), Markup("<img") + attrs, 1)

    def _get_src_urls(self, record, field_name, options):
        if self._cc_watermark_mode() == "style":
            # No server-side processing: use the standard /web/image pipeline.
            return super()._get_src_urls(record, field_name, options)

        max_size = None
        if options.get("resize"):
            max_size = options.get("resize")
        else:
            max_width = options.get("max_width", 0)
            max_height = options.get("max_height", 0)
            if max_width or max_height:
                max_size = f"{max_width}x{max_height}"

        sha = hashlib.sha512(
            str(getattr(record, "write_date", fields.Datetime.now())).encode()
        ).hexdigest()[:7]
        max_size = "" if max_size is None else f"/{max_size}"

        if options.get("filename-field") and options["filename-field"] in record and record[options["filename-field"]]:
            filename = record[options["filename-field"]]
        elif options.get("filename"):
            filename = options["filename"]
        else:
            filename = record.display_name
        filename = (filename or "name").replace("/", "-").replace("\\", "-").replace("..", "--")

        src = "/cc_textile/watermark/%s/%s/%s%s/%s?unique=%s" % (
            record._name,
            record.id,
            options.get("preview_image", field_name),
            max_size,
            url_quote(filename),
            sha,
        )

        src_zoom = None
        if options.get("zoom") and getattr(record, options["zoom"], None):
            src_zoom = "/cc_textile/watermark/%s/%s/%s%s/%s?unique=%s" % (
                record._name,
                record.id,
                options["zoom"],
                max_size,
                url_quote(filename),
                sha,
            )
        elif options.get("zoom"):
            src_zoom = options["zoom"]

        return src, src_zoom
