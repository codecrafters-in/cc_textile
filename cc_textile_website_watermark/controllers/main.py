import base64
import io
import threading
import time
from collections import OrderedDict

from PIL import Image, ImageDraw, ImageFont, ImageOps
from werkzeug.exceptions import Forbidden, NotFound

from odoo import http
from odoo.http import request

_ALLOWED_MODELS = {"product.template", "product.product", "product.image"}
_ALLOWED_SIZES = {128, 256, 512, 768, 1024, 1280, 1920}
_CACHE_MAX_ITEMS = 768
_CACHE_TTL_SECONDS = 10 * 60
_CACHE = OrderedDict()
_CACHE_LOCK = threading.RLock()
_FONT_PATHS = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def _clamp(value, minimum, maximum, default):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, value))


def _cache_get(key):
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if not cached:
            return None
        expires_at, payload = cached
        if expires_at <= now:
            _CACHE.pop(key, None)
            return None
        _CACHE.move_to_end(key)
        return payload


def _cache_set(key, payload):
    expires_at = time.monotonic() + _CACHE_TTL_SECONDS
    with _CACHE_LOCK:
        _CACHE[key] = (expires_at, payload)
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX_ITEMS:
            _CACHE.popitem(last=False)


def _load_font(size):
    for path in _FONT_PATHS:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _build_watermark_text(partner):
    clean_name = " ".join((partner.display_name or partner.name or "Customer").split())
    return f"{clean_name}-{partner.id}"


def _draw_stock_style_watermark(image, text, opacity):
    width, height = image.size
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    font_size = max(15, min(34, int(min(width, height) / 16)))
    font = _load_font(font_size)
    bbox = draw.textbbox((0, 0), text, font=font)
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    padding_x = max(14, font_size // 2)
    padding_y = max(8, font_size // 3)
    stamp = Image.new("RGBA", (text_width + padding_x * 2, text_height + padding_y * 2), (0, 0, 0, 0))
    stamp_draw = ImageDraw.Draw(stamp)
    text_alpha = max(opacity, 72)
    stamp_draw.text(
        (padding_x, padding_y),
        text,
        font=font,
        fill=(255, 255, 255, min(135, text_alpha)),
        stroke_width=1,
        stroke_fill=(0, 0, 0, max(18, text_alpha // 3)),
    )
    stamp = stamp.rotate(-38, expand=True, resample=Image.Resampling.BICUBIC)

    step_x = max(stamp.width + font_size * 3, int(width * 0.30))
    step_y = max(stamp.height + font_size * 4, int(height * 0.28))
    start_x = -stamp.width * 2
    start_y = -stamp.height * 2
    row = 0
    for y in range(start_y, height + stamp.height * 2, step_y):
        row_offset = -(step_x // 2) if row % 2 else 0
        for x in range(start_x + row_offset, width + stamp.width * 2, step_x):
            overlay.alpha_composite(stamp, (x, y))
        row += 1

    return Image.alpha_composite(image.convert("RGBA"), overlay)


def _encode_display_image(image, quality):
    output = io.BytesIO()
    try:
        image.save(output, format="JPEG", quality=quality, optimize=True)
        return output.getvalue(), "image/jpeg"
    except KeyError:
        # Some minimal Pillow builds miss optional encoders. PNG is slower/larger
        # but avoids a broken route if JPEG support is unavailable.
        output = io.BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue(), "image/png"


def _render_watermarked_image(record, max_px, partner, website):
    source_field = f"image_{max_px}" if f"image_{max_px}" in record._fields else "image_1920"
    raw = record[source_field] or record.image_1920
    if not raw:
        raise NotFound()

    image_bytes = base64.b64decode(raw)
    image = Image.open(io.BytesIO(image_bytes))
    image = ImageOps.exif_transpose(image)
    image.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)

    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA")
    if image.mode == "RGB":
        image = image.convert("RGBA")

    opacity = _clamp(website.cc_textile_watermark_opacity, 10, 100, 52)
    quality = _clamp(website.cc_textile_watermark_quality, 40, 95, 78)
    text = _build_watermark_text(partner)
    watermarked = _draw_stock_style_watermark(image, text, opacity)

    background = Image.new("RGB", watermarked.size, (255, 255, 255))
    if watermarked.mode == "RGBA":
        background.paste(watermarked, mask=watermarked.getchannel("A"))
    else:
        background.paste(watermarked)

    return _encode_display_image(background, quality)


class CCTextileWebsiteWatermark(http.Controller):
    @http.route(
        "/cc_textile/watermark/<string:model_name>/<int:record_id>/<int:max_px>",
        type="http",
        auth="public",
        website=True,
        sitemap=False,
    )
    def watermarked_product_image(self, model_name, record_id, max_px, **kwargs):
        if request.env.user._is_public():
            raise Forbidden()
        if model_name not in _ALLOWED_MODELS:
            raise NotFound()
        max_px = max_px if max_px in _ALLOWED_SIZES else 512

        website = request.website
        if not website.cc_textile_watermark_enabled:
            raise NotFound()

        record = request.env[model_name].sudo().browse(record_id).exists()
        if not record:
            raise NotFound()

        partner = request.env.user.partner_id.sudo()
        record_write_date = record.write_date or record.create_date
        partner_write_date = partner.write_date or partner.create_date
        cache_key = (
            request.env.cr.dbname,
            model_name,
            record.id,
            max_px,
            fields_to_string(record_write_date),
            partner.id,
            fields_to_string(partner_write_date),
            _clamp(website.cc_textile_watermark_opacity, 10, 100, 52),
            _clamp(website.cc_textile_watermark_quality, 40, 95, 78),
        )
        cached = _cache_get(cache_key)
        if cached is None:
            payload, content_type = _render_watermarked_image(record, max_px, partner, website)
            cached = (payload, content_type)
            _cache_set(cache_key, cached)
        payload, content_type = cached

        headers = [
            ("Content-Type", content_type),
            ("Cache-Control", "private, max-age=300"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        return request.make_response(payload, headers=headers)


def fields_to_string(value):
    return value.isoformat() if value else ""
