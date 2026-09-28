import random
import re
import string

from odoo import models
from odoo.tools import float_is_zero, format_amount

from .res_company import DEFAULT_PRICE_CODE

DESIGN_WORD_RE = re.compile(r"\bdesign\s*[:#-]?\s*([A-Za-z0-9/-]*\d[A-Za-z0-9/-]*)", re.IGNORECASE)
COPY_SUFFIX_RE = re.compile(r"(\s*\(copy\))+\s*$", re.IGNORECASE)
MIN_RANGE_SIZES = 3
MISSING_PRICE_LENGTH = 3


def cc_textile_design_number(name):
    """Design number from a product name.

    ``"Design 1214 — XL — GAJRI (copy)"`` -> ``"1214"``. Without the word
    "Design", falls back to the first token with at least 3 digits (same rule
    as the website watermark label).
    """
    name = name or ""
    match = DESIGN_WORD_RE.search(name)
    if match:
        return match.group(1).strip("-/")
    for token in re.split(r"[\s,—–]+", name):
        token = token.strip("()[]-/.")
        if sum(char.isdigit() for char in token) >= 3:
            return token
    return ""


def cc_textile_encode_price(amount, price_code):
    """``123`` -> ``"OTM"`` with the default ``ZOTMFVSYEN`` mapping.

    A missing or non-positive amount prints random letters that are not part
    of the mapping, so the value can't be decoded into a (wrong) price.
    """
    price_code = (price_code or DEFAULT_PRICE_CODE).strip().upper()
    if not amount or amount <= 0:
        pool = [char for char in string.ascii_uppercase if char not in price_code]
        return "".join(random.choice(pool) for _dummy in range(MISSING_PRICE_LENGTH))
    return "".join(price_code[int(digit)] for digit in str(int(round(amount))))


class ProductProduct(models.Model):
    _inherit = "product.product"

    # ------------------------------------------------------------------
    # Label heading: "<other name> - <design>"
    # ------------------------------------------------------------------
    def _cc_textile_label_clean_name(self):
        self.ensure_one()
        return COPY_SUFFIX_RE.sub("", self.product_tmpl_id.name or "").strip()

    def _cc_textile_label_categories(self):
        """Return ``(other_name_categ, root_categ)`` from the website categories.

        The "other name" is a child category (e.g. "Bundles / 3 Piece").
        Hand-made children win over the ones auto-named after a bundle
        template, and children of the Bundles/Sets roots win over any other
        child. ``root_categ`` is the top-level category used when no child
        exists (e.g. "Bundles").
        """
        self.ensure_one()
        categs = self.product_tmpl_id.public_categ_ids
        if not categs:
            return self.env["product.public.category"], self.env["product.public.category"]
        kit_roots = (
            self.env.ref("cc_textile_set_builder.cc_textile_bundle_public_category", raise_if_not_found=False)
            or self.env["product.public.category"]
        ) | (
            self.env.ref("cc_textile_set_builder.cc_textile_set_public_category", raise_if_not_found=False)
            or self.env["product.public.category"]
        )
        template_names = {
            (name or "").strip().lower()
            for name in self.env["cc.textile.bundle.template"]
            .with_context(active_test=False).search([]).mapped("name")
        }

        def child_key(categ):
            return (
                categ.parent_id not in kit_roots,
                (categ.name or "").strip().lower() in template_names,
                categ.sequence,
                categ.id,
            )

        def root_key(categ):
            return (categ not in kit_roots, categ.sequence, categ.id)

        children = categs.filtered("parent_id").sorted(key=child_key)
        roots = categs.filtered(lambda categ: not categ.parent_id).sorted(key=root_key)
        root = roots[:1] or children[:1].parent_id
        return children[:1], root

    def _cc_textile_label_heading(self):
        self.ensure_one()
        design = cc_textile_design_number(self.product_tmpl_id.name)
        other, root = self._cc_textile_label_categories()
        if other and design:
            return "%s - %s" % (other.name, design)
        if root and design:
            return "%s - %s" % (root.name, design)
        if other:
            return other.name
        return self._cc_textile_label_clean_name()

    # ------------------------------------------------------------------
    # Sizes
    # ------------------------------------------------------------------
    def _cc_textile_label_sizes(self):
        """Size values of the leaf garments, in attribute order."""
        self.ensure_one()
        size_attribute = self.env["cc.textile.bundle.composer"]._cc_textile_axis_attributes()[1]
        if not size_attribute:
            return self.env["product.attribute.value"]
        leaves = self.browse(list(self._cc_textile_explode_leaf_quantities()))
        values = leaves.product_template_attribute_value_ids.filtered(
            lambda ptav: ptav.attribute_id == size_attribute
        ).product_attribute_value_id
        return values.sorted(key=lambda value: (value.sequence, value.id))

    def _cc_textile_label_size_text(self):
        """``"M to XXL"`` for a continuous run of sizes, ``"S, M, XL"`` otherwise."""
        self.ensure_one()
        sizes = self._cc_textile_label_sizes()
        if len(sizes) >= MIN_RANGE_SIZES:
            ordered = sizes.attribute_id.value_ids.sorted(key=lambda value: (value.sequence, value.id))
            positions = [ordered.ids.index(size.id) for size in sizes]
            if positions[-1] - positions[0] + 1 == len(positions):
                return "%s to %s" % (sizes[0].name, sizes[-1].name)
        return ", ".join(sizes.mapped("name"))

    # ------------------------------------------------------------------
    # Coded prices (per set)
    # ------------------------------------------------------------------
    def _cc_textile_label_set_divisor(self):
        """A bundle label shows the price of one set: bundle price / set count."""
        self.ensure_one()
        bundle = self.product_tmpl_id.cc_textile_bundle_id
        if bundle and bundle.kind == "bundle":
            return bundle._cc_textile_set_count() or 1
        return 1

    def _cc_textile_label_cost(self):
        """Unit cost; kits fall back to the summed cost of their garments."""
        self.ensure_one()
        template = self.product_tmpl_id
        if template.cc_textile_bundle_id or template.cc_textile_set_option_id:
            leaf_quantities = self._cc_textile_explode_leaf_quantities()
            leaves = self.browse(list(leaf_quantities))
            leaf_cost = sum(leaf.standard_price * leaf_quantities[leaf.id] for leaf in leaves)
            if leaf_cost:
                return leaf_cost
        return self.standard_price

    def _cc_textile_label_prices(self):
        """``[(prefix, amount_per_set_or_None)]``: customer types, then cost."""
        self.ensure_one()
        divisor = self._cc_textile_label_set_divisor()
        customer_types = self.env["cc.textile.customer.type"].search(
            [("cc_textile_label_prefix", "!=", False)],
        ).sorted(key=lambda ct: (ct.cc_textile_label_sequence, ct.sequence, ct.id))
        prices = []
        for customer_type in customer_types:
            pricelist = customer_type.pricelist_id
            amount = pricelist._get_product_price(self, 1.0) if pricelist else None
            prices.append((customer_type.cc_textile_label_prefix, amount and amount / divisor))
        company = self.company_id or self.env.company
        cost = self._cc_textile_label_cost()
        prices.append((company.cc_textile_label_cost_prefix or "C", cost and cost / divisor))
        return prices

    def _cc_textile_label_price_codes(self):
        self.ensure_one()
        price_code = (self.company_id or self.env.company).cc_textile_label_price_code
        return [
            "%s%s" % (prefix.strip().upper(), cc_textile_encode_price(amount, price_code))
            for prefix, amount in self._cc_textile_label_prices()
        ]

    def _cc_textile_label_sale_price_text(self):
        """Sales price as printed on the "with price" labels: ``₹ 2,200``."""
        self.ensure_one()
        currency = self.currency_id or self.env.company.currency_id
        amount = self.lst_price
        whole = float_is_zero(amount - round(amount), precision_digits=currency.decimal_places)
        return format_amount(self.env, amount, currency, trailing_zeroes=not whole)

    # ------------------------------------------------------------------
    def _cc_textile_label_values(self):
        self.ensure_one()
        company = self.company_id or self.env.company
        return {
            "title": company.name,
            "heading": self._cc_textile_label_heading(),
            "sizes": self._cc_textile_label_size_text(),
            "price_codes": self._cc_textile_label_price_codes(),
            "sale_price": self._cc_textile_label_sale_price_text(),
        }
