"""Text shown in the customer watermark painted over product images.

Kept as plain functions so the QWeb image field and the CSS-background helper
on ``website`` build exactly the same label from their different starting
points (a ``product.image``/variant record on one side, a template on the
other).
"""

import re

# Split a product name into words. Textile names separate the design number
# from the sizes/colours with spaces, commas or dashes -- e.g.
# "Design 3123, XXl COLORS" or "Design V-1533 - M, L, XL, XXL - RANI".
_TOKEN_SPLIT_RE = re.compile(r"[\s,;|]+")
# Trim punctuation hanging off a token ("3123," -> "3123") while keeping the
# separators *inside* a code intact ("V-1533", "SR/220").
_TRIM_RE = re.compile(r"^[^\w]+|[^\w]+$")
_DIGIT_RUN_RE = re.compile(r"\d+")
# A real design number is at least this many digits. Below it the token is far
# more likely to be part of the description ("3PC", "2 Pcs") than the design.
_MIN_DESIGN_DIGITS = 3


def cc_textile_design_code(name):
    """Return the design number inside ``name``, or '' when it has none.

    The first token holding a run of >= 3 digits wins, so "LADIES 3PC SUIT
    4521" gives "4521" rather than "3PC". If no token clears that bar the
    first token with any digit is used, and a name with no digits at all
    returns '' -- the caller then falls back to the whole name.

    Any prefix glued to the number is kept, because it is part of how the
    design is referred to: "V-1533" stays "V-1533", "3123," becomes "3123".
    """
    numbered = []
    for raw_token in _TOKEN_SPLIT_RE.split(name or ""):
        token = _TRIM_RE.sub("", raw_token)
        if token and _DIGIT_RUN_RE.search(token):
            numbered.append(token)
    if not numbered:
        return ""
    for token in numbered:
        if max(len(run) for run in _DIGIT_RUN_RE.findall(token)) >= _MIN_DESIGN_DIGITS:
            return token
    return numbered[0]


def cc_textile_watermark_labels(partner_id, product_name):
    """Return ``(text, short)`` for the watermark over one product image.

    ``short`` is the partner id alone, the fallback used when the image is too
    small for the full label. ``text`` leads with that same id so the traceable
    part survives a truncation, then names the design as compactly as it can:

        "Design 3123, XXl COLORS"  ->  "#42-3123"
        "Cotton Saree Red"         ->  "#42 - Cotton Saree Red"

    A design number says everything the customer needs and keeps the stamp
    small enough to tile over a thumbnail; only a name without one falls back
    to printing the name in full.
    """
    short = "#%s" % partner_id
    design_code = cc_textile_design_code(product_name)
    if design_code:
        return "%s-%s" % (short, design_code), short
    name = " ".join((product_name or "").split())
    return ("%s · %s" % (short, name) if name else short), short
