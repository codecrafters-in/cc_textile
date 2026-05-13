import hashlib
from werkzeug.urls import url_quote

from odoo import fields, models


class CCTextileWatermarkQWebFieldImage(models.AbstractModel):
    _name = "ir.qweb.field.cc_textile_watermark_image"
    _inherit = "ir.qweb.field.image"
    _description = "CC Textile Watermarked Image Field"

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
        return super().record_to_html(record, field_name, options)

    def _get_src_urls(self, record, field_name, options):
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
