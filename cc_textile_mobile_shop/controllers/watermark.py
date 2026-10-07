"""The app's per-customer watermark.

Same idea as cc_textile_website_watermark (the customer's name + id baked
into the pixels), tuned for phone screens where pictures are small and many
kurtis are light: white text with a dark outline so it reads on light *and*
dark cloth, a tile size that scales down with the picture, and a small solid
name tag in the corner that stays legible even on a thumbnail.

Every picture the app serves goes through here except the shop's own logo.
"""

from PIL import Image, ImageDraw, ImageOps

from odoo.addons.cc_textile_website_watermark.controllers import main as base

# Bump to regenerate every cached picture after changing the drawing.
VERSION = "app-2"


def _clamp(value, low, high, default):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _stamp(text, font_size, alpha):
    font = base._load_font(font_size)
    stroke = max(1, font_size // 11)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.textbbox((0, 0), text, font=font, stroke_width=stroke)
    pad = stroke + 3
    stamp = Image.new("RGBA", (right - left + pad * 2, bottom - top + pad * 2), (0, 0, 0, 0))
    ImageDraw.Draw(stamp).text(
        (pad - left, pad - top), text, font=font,
        fill=(255, 255, 255, alpha), stroke_width=stroke, stroke_fill=(0, 0, 0, int(alpha * 0.55)),
    )
    return stamp.rotate(-30, expand=True, resample=Image.Resampling.BICUBIC)


def _corner_tag(image, text):
    width, height = image.size
    font_size = max(10, min(18, int(min(width, height) / 26)))
    font = base._load_font(font_size)
    draw = ImageDraw.Draw(image)
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    pad_x, pad_y = max(4, font_size // 2), max(2, font_size // 4)
    box_w, box_h = right - left + pad_x * 2, bottom - top + pad_y * 2
    x, y = max(4, width // 60), height - box_h - max(4, height // 60)
    tag = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    tag_draw = ImageDraw.Draw(tag)
    tag_draw.rounded_rectangle((0, 0, box_w - 1, box_h - 1), radius=box_h // 3, fill=(0, 0, 0, 120))
    tag_draw.text((pad_x - left, pad_y - top), text, font=font, fill=(255, 255, 255, 235))
    image.alpha_composite(tag, (x, y))


def draw(image, text, opacity=52):
    """Return ``image`` (RGBA) with the tiled stamp and the corner tag."""
    width, height = image.size
    font_size = max(11, min(36, int(min(width, height) / 13)))
    alpha = _clamp(100 + _clamp(opacity, 10, 100, 52), 120, 200, 152)
    stamp = _stamp(text, font_size, alpha)
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    step_x = max(stamp.width + font_size * 2, int(width * 0.42))
    step_y = max(stamp.height + font_size * 2, int(height * 0.30))
    for row, y in enumerate(range(-stamp.height, height + stamp.height, step_y)):
        offset = -(step_x // 2) if row % 2 else 0
        for x in range(-stamp.width + offset, width + stamp.width, step_x):
            overlay.alpha_composite(stamp, (x, y))
    marked = Image.alpha_composite(image, overlay)
    _corner_tag(marked, text)
    return marked


def render(env, image_bytes, partner, website):
    """Watermarked ``(payload, content_type)`` for ``partner``."""
    image_bytes, image = base._open_image(env, image_bytes)
    image = ImageOps.exif_transpose(image).convert("RGBA")
    marked = draw(image, base._build_watermark_text(partner), website.cc_textile_watermark_opacity)
    quality = _clamp(website.cc_textile_watermark_quality, 40, 95, 78)
    return base._encode_display_image(marked, quality)
