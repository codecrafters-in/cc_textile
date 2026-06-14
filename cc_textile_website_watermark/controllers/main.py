import base64
import binascii
import hashlib
import io
import threading
import time
from collections import OrderedDict

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
from werkzeug.exceptions import Forbidden, NotFound
from werkzeug.http import http_date

from odoo import http
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools.image import image_guess_size_from_field_name
from odoo.tools.mimetypes import guess_mimetype

_ALLOWED_MODELS = {"product.template", "product.product", "product.image"}
_ALLOWED_IMAGE_FIELDS = {"image_1920", "image_1024", "image_512", "image_256", "image_128"}
# Cap the watermark working resolution when a full-size image is requested for
# display. Watermarking the image_1920 original is the dominant CPU cost; 1024
# keeps product detail / zoom views sharp while cutting compositing + encode
# work roughly 4x.
_WATERMARK_MAX_DIM = 1024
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


def _fields_to_string(value):
    return value.isoformat() if value else ""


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
    stamp = Image.new(
        "RGBA",
        (text_width + padding_x * 2, text_height + padding_y * 2),
        (0, 0, 0, 0),
    )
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


def _flatten_for_jpeg(image):
    if image.mode != "RGBA":
        return image.convert("RGB")
    background = Image.new("RGB", image.size, (255, 255, 255))
    background.paste(image, mask=image.getchannel("A"))
    return background


def _encode_display_image(image, quality):
    # WebP encodes far faster than an optimized PNG, keeps transparency, and
    # produces smaller payloads than JPEG at the same quality. Fall back to
    # JPEG if the runtime Pillow lacks WebP support.
    output = io.BytesIO()
    try:
        image.save(output, format="WEBP", quality=quality, method=4)
        return output.getvalue(), "image/webp"
    except (KeyError, OSError, ValueError):
        output = io.BytesIO()
        image = _flatten_for_jpeg(image)
        image.save(output, format="JPEG", quality=quality, optimize=True)
        return output.getvalue(), "image/jpeg"


def _find_webp_jpeg_alternate(env, image_bytes):
    if guess_mimetype(image_bytes, default="") != "image/webp":
        return None
    Attachment = env["ir.attachment"].sudo()
    checksum = Attachment._compute_checksum(image_bytes)
    origins = Attachment.search([
        ["id", "!=", False],
        ["checksum", "=", checksum],
    ])
    if not origins:
        return None
    converted = Attachment.search([
        ["id", "!=", False],
        ["res_model", "=", "ir.attachment"],
        ["res_id", "in", origins.ids],
        ["mimetype", "=", "image/jpeg"],
    ], limit=1)
    if not converted or not converted.datas:
        return None
    try:
        return base64.b64decode(converted.datas, validate=True)
    except (binascii.Error, ValueError):
        return None


def _open_image(env, image_bytes):
    try:
        image = Image.open(io.BytesIO(image_bytes))
        image.load()
        return image_bytes, image
    except (OSError, UnidentifiedImageError):
        alternate = _find_webp_jpeg_alternate(env, image_bytes)
        if not alternate:
            raise
        image = Image.open(io.BytesIO(alternate))
        image.load()
        return alternate, image


def _stream_to_bytes(stream):
    if stream.type == "data":
        return stream.data
    if stream.type == "path":
        with open(stream.path, "rb") as image_file:
            return image_file.read()
    return None


def _get_odoo_image_stream(record, field, width=0, height=0, filename=None, crop=False):
    try:
        return request.env["ir.binary"]._get_image_stream_from(
            record,
            field,
            filename=filename,
            width=width,
            height=height,
            crop=crop,
        )
    except UserError as exc:
        if request.params.get("download"):
            raise request.not_found() from exc
        if (width, height) == (0, 0):
            width, height = image_guess_size_from_field_name(field)
        placeholder = request.env.ref("web.image_placeholder").sudo()
        stream = request.env["ir.binary"]._get_image_stream_from(
            placeholder,
            "raw",
            width=width,
            height=height,
            crop=crop,
        )
        stream.public = False
        return stream


def _render_watermarked_stream(stream, partner, website):
    image_bytes = _stream_to_bytes(stream)
    if not image_bytes:
        raise NotFound()

    image_bytes, image = _open_image(request.env, image_bytes)
    image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA")
    if image.mode == "RGB":
        image = image.convert("RGBA")

    opacity = _clamp(website.cc_textile_watermark_opacity, 10, 100, 52)
    quality = _clamp(website.cc_textile_watermark_quality, 40, 95, 78)
    text = _build_watermark_text(partner)
    watermarked = _draw_stock_style_watermark(image, text, opacity)
    return _encode_display_image(watermarked, quality)


class CCTextileWebsiteWatermark(http.Controller):
    @http.route([
        "/cc_textile/watermark/<string:model>/<int:id>/<string:field>",
        "/cc_textile/watermark/<string:model>/<int:id>/<string:field>/<string:filename>",
        "/cc_textile/watermark/<string:model>/<int:id>/<string:field>/<int:width>x<int:height>",
        "/cc_textile/watermark/<string:model>/<int:id>/<string:field>/<int:width>x<int:height>/<string:filename>",
    ], type="http", auth="public", readonly=True, website=True, sitemap=False)
    def watermarked_product_image(
        self,
        model,
        id,
        field="image_1920",
        filename=None,
        width=0,
        height=0,
        crop=False,
        access_token=None,
        nocache=False,
        **kwargs,
    ):
        if request.env.user._is_public():
            raise Forbidden()
        if model not in _ALLOWED_MODELS or field not in _ALLOWED_IMAGE_FIELDS:
            raise NotFound()

        website = request.website
        if not website.cc_textile_watermark_enabled:
            raise NotFound()

        record = request.env["ir.binary"]._find_record(
            None,
            model,
            int(id),
            access_token,
            field=field,
        )
        eff_width, eff_height = int(width), int(height)
        if (eff_width, eff_height) == (0, 0):
            eff_width = eff_height = _WATERMARK_MAX_DIM

        stream = _get_odoo_image_stream(
            record,
            field,
            width=eff_width,
            height=eff_height,
            filename=filename,
            crop=crop,
        )

        partner = request.env.user.partner_id.sudo()
        cache_key = (
            request.env.cr.dbname,
            model,
            id,
            field,
            eff_width,
            eff_height,
            crop,
            _fields_to_string(record.write_date or record.create_date),
            partner.id,
            _fields_to_string(partner.write_date or partner.create_date),
            _clamp(website.cc_textile_watermark_opacity, 10, 100, 52),
            _clamp(website.cc_textile_watermark_quality, 40, 95, 78),
        )

        # The cache key already varies with everything that changes the rendered
        # output (image, customer, size, settings), so it doubles as a strong
        # ETag. Honour conditional requests so repeat visits get a cheap 304
        # instead of re-downloading (and possibly re-rendering) the image.
        etag = '"%s"' % hashlib.sha1(repr(cache_key).encode()).hexdigest()
        if not nocache and request.httprequest.headers.get("If-None-Match") == etag:
            return request.make_response("", status=304, headers=[
                ("ETag", etag),
                ("Cache-Control", "private, max-age=3600"),
            ])

        cached = None if nocache else _cache_get(cache_key)
        if cached is None:
            payload, content_type = _render_watermarked_stream(stream, partner, website)
            cached = (payload, content_type)
            if not nocache:
                _cache_set(cache_key, cached)
        payload, content_type = cached

        last_modified = record.write_date or record.create_date
        headers = [
            ("Content-Type", content_type),
            ("Cache-Control", "no-store" if nocache else "private, max-age=3600"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        if not nocache:
            headers.append(("ETag", etag))
            if last_modified:
                headers.append(("Last-Modified", http_date(last_modified)))
        return request.make_response(payload, headers=headers)
