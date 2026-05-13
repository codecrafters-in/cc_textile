from datetime import datetime

from werkzeug.exceptions import Forbidden, NotFound

from odoo.http import Controller, request, route

from odoo.addons.cc_textile_website_watermark.controllers.main import (
    _cache_get,
    _cache_set,
    _clamp,
    _fields_to_string,
    _get_odoo_image_stream,
    _render_watermarked_stream,
)


_ALLOWED_IMAGE_FIELDS = {"image_1920", "image_1024", "image_512", "image_256", "image_128"}


class CCTextileSetBuilderWatermark(Controller):

    @route(
        "/cc_textile/set_builder/watermark/cart_combo/<int:line_id>/<string:field>",
        type="http",
        auth="public",
        website=True,
        readonly=True,
        sitemap=False,
    )
    def cart_combo_item_image(self, line_id, field="image_128", **kwargs):
        if request.env.user._is_public():
            raise Forbidden()
        if field not in _ALLOWED_IMAGE_FIELDS:
            raise NotFound()

        website = request.website
        if not website.cc_textile_watermark_enabled:
            raise NotFound()

        order = request.cart
        line = request.env["sale.order.line"].sudo().browse(line_id).exists()
        if (
            not order
            or not line
            or line.order_id.id != order.sudo().id
            or not line.combo_item_id
            or not line.linked_line_id.product_template_id.cc_textile_set_id
        ):
            raise NotFound()

        product = line.product_id.sudo()
        stream = _get_odoo_image_stream(product, field)
        partner = request.env.user.partner_id.sudo()
        cache_key = (
            request.env.cr.dbname,
            "cc_textile_set_builder_watermark.cart_combo",
            line.id,
            product._name,
            product.id,
            field,
            _fields_to_string(product.write_date or product.create_date),
            partner.id,
            _fields_to_string(partner.write_date or partner.create_date),
            _clamp(website.cc_textile_watermark_opacity, 10, 100, 52),
            _clamp(website.cc_textile_watermark_quality, 40, 95, 78),
        )
        cached = _cache_get(cache_key)
        if cached is None:
            payload, content_type = _render_watermarked_stream(stream, partner, website)
            cached = (payload, content_type)
            _cache_set(cache_key, cached)
        payload, content_type = cached

        return request.make_response(payload, headers=[
            ("Content-Type", content_type),
            ("Cache-Control", "private, max-age=300"),
            ("X-Content-Type-Options", "nosniff"),
            ("Last-Modified", datetime.utcnow().strftime("%a, %d %b %Y %H:%M:%S GMT")),
        ])
