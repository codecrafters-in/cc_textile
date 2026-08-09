from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Everything the tablet may change, keyed by the record that owns it. The detail
# payload advertises these same keys as ``can_edit``, so the phone renders a lock
# on anything absent instead of the two sides drifting apart.
EDITABLE_TEMPLATE_FIELDS = {
    "name",
    "categ_id",
    "description_sale",
    "sale_ok",
    "purchase_ok",
    "list_price",
    "is_published",
    "public_categ_ids",
    "cc_textile_visible_customer_type_ids",
    "cc_textile_visible_state_ids",
    "cc_textile_visibility_country_id",
    "active",
}
EDITABLE_VARIANT_FIELDS = {
    "default_code",
    "barcode",
    "standard_price",
    "weight",
    "volume",
}
# Shown, never writable from the phone: structural, or owned by another flow.
LOCKED_KEYS = {
    "kind", "kit_code", "attributes", "uom", "type", "contents", "used_in", "stock",
}


class ProductProduct(models.Model):
    """Read + guarded write for the tablet's Inventory screen.

    One call returns everything the composer collects for a product -- prices,
    photos, the bundle/set/garment relationship, kit-aware stock, B2B visibility
    -- and one call writes back the subset that is safe to change from a phone.

    Structure stays out of reach on purpose: kit contents, attributes and stock
    quantities are owned by the bundle builder and the transfer flows, where the
    invariants live. They are still *shown* here, flagged locked, so the screen is
    a complete picture rather than a partial one.
    """

    _inherit = "product.product"

    # Readable straight off the variant, so the Inventory list can badge each
    # row as a bundle / set / plain garment without extra round trips.
    cc_textile_kit_kind = fields.Selection(
        related="product_tmpl_id.cc_textile_kit_kind",
        string="Kit Type",
        readonly=True,
    )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_tablet_image_uris(self, record, limit=10):
        """Cover first, then the gallery in sequence, as data URIs."""
        uris = []
        if record.image_512:
            uris.append("data:image/jpeg;base64,%s" % record.image_512.decode())
        extra = (
            record.product_variant_image_ids
            if record._name == "product.product"
            else record.product_template_image_ids
        )
        for image in extra.sorted(lambda r: (r.sequence, r.id)):
            if len(uris) >= limit:
                break
            if image.image_512:
                uris.append("data:image/jpeg;base64,%s" % image.image_512.decode())
        return uris

    def _cc_textile_tablet_thumb(self):
        self.ensure_one()
        if self.image_128:
            return "data:image/jpeg;base64,%s" % self.image_128.decode()
        return False

    def _cc_textile_tablet_kit(self):
        """The cc.textile.bundle wrapper behind this variant, if it is a kit."""
        self.ensure_one()
        template = self.product_tmpl_id
        if "cc_textile_bundle_id" not in template._fields:
            return self.env["cc.textile.bundle"]
        return template.cc_textile_bundle_id

    @api.model
    def _cc_textile_tablet_ref(self, record):
        """A {id, name} pair, or False — the shape every picker expects."""
        if not record:
            return False
        return {"id": record.id, "name": record.display_name}

    @api.model
    def _cc_textile_tablet_refs(self, records):
        return [{"id": r.id, "name": r.display_name} for r in records]

    def _cc_textile_tablet_customer_type_prices(self):
        """One row per customer type that can price this product."""
        self.ensure_one()
        if "cc.textile.customer.type" not in self.env:
            return []
        types = self.env["cc.textile.customer.type"].search([
            ("active", "=", True),
            ("pricelist_id", "!=", False),
        ])
        rows = []
        for customer_type in types:
            try:
                price = customer_type.pricelist_id._get_product_price(self, 1.0)
            except Exception:
                price = self.lst_price
            rows.append({
                "id": customer_type.id,
                "name": customer_type.display_name,
                "price": price,
                # Flags a price that is just the list price falling through.
                "is_list_price": abs(price - self.lst_price) < 0.01,
            })
        return rows

    @api.model
    def _cc_textile_tablet_can_edit(self):
        """Logical keys the phone may change, filtered to fields that exist."""
        Template = self.env["product.template"]
        keys = [f for f in sorted(EDITABLE_TEMPLATE_FIELDS) if f in Template._fields]
        keys += [f for f in sorted(EDITABLE_VARIANT_FIELDS) if f in self._fields]
        # Photos and customer-type prices go through their own writers.
        keys.append("images")
        if "cc.textile.customer.type" in self.env and hasattr(
            self, "_cc_textile_apply_customer_type_price"
        ):
            keys.append("customer_type_prices")
        return keys

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------
    @api.model
    def cc_textile_tablet_product_detail(self, product_id):
        product = self.browse(product_id).exists()
        if not product:
            raise UserError(_("Product not found."))
        product.ensure_one()
        template = product.product_tmpl_id
        kit = product._cc_textile_tablet_kit()
        fields_t = template._fields
        fields_v = product._fields

        attributes = [
            {"name": value.attribute_id.display_name, "value": value.name}
            for value in product.product_template_attribute_value_ids
        ]

        # One level down: a bundle's sets, a set's garments.
        contents = []
        for line in kit.line_ids.sorted(lambda l: (l.sequence, l.id)) if kit else []:
            child = line.product_id
            child_kit = (
                child.product_tmpl_id.cc_textile_bundle_id
                if "cc_textile_bundle_id" in child.product_tmpl_id._fields
                else self.env["cc.textile.bundle"]
            )
            contents.append({
                "product_id": child.id,
                "name": child.display_name,
                "quantity": line.quantity,
                "kind": child_kit.kind or False,
                "barcode": child.barcode or "",
                "price": child.lst_price,
                "on_hand": child.qty_available,
                "image": child._cc_textile_tablet_thumb(),
            })

        # One level up: the kits that contain this product.
        used_in = []
        parent_lines = self.env["cc.textile.bundle.line"].search([("product_id", "=", product.id)])
        for parent in parent_lines.bundle_id:
            parent_product = parent.product_id
            used_in.append({
                "product_id": parent_product.id if parent_product else False,
                "name": parent.name,
                "kind": parent.kind,
                "image": parent_product._cc_textile_tablet_thumb() if parent_product else False,
            })

        cost = product.standard_price
        price = product.lst_price
        margin = price - cost

        sellable = False
        if (
            "cc_textile_sellable_qty" in fields_t
            and "cc_textile_show_kit_forecast" in fields_t
            and template.cc_textile_show_kit_forecast
        ):
            sellable = template.cc_textile_sellable_qty

        return {
            "id": product.id,
            "template_id": template.id,
            "name": product.display_name,
            "template_name": template.name,
            "default_code": product.default_code or "",
            "barcode": product.barcode or "",
            "description_sale": template.description_sale or "",
            "category": product._cc_textile_tablet_ref(template.categ_id),
            "uom": product.uom_id.display_name or "",
            "type": product.type,
            "attributes": attributes,
            "variant_count": template.product_variant_count,
            "write_date": fields.Datetime.to_string(product.write_date or template.write_date) or "",
            # False for a plain garment, else "bundle" / "set".
            "kind": kit.kind or False,
            "kit_code": kit.code or "",
            "images": product._cc_textile_tablet_image_uris(product)
                      or product._cc_textile_tablet_image_uris(template),
            "price": {
                "list": price,
                "cost": cost,
                "margin": margin,
                "margin_pct": round(margin / cost * 100, 1) if cost else 0.0,
            },
            "customer_type_prices": product._cc_textile_tablet_customer_type_prices(),
            "stock": {
                "on_hand": product.qty_available,
                "free": product.free_qty,
                "forecast": product.virtual_available,
                "incoming": product.incoming_qty,
                "outgoing": product.outgoing_qty,
                # Kits have no stock of their own — this is what they can build.
                "sellable": sellable,
            },
            "flags": {
                "active": product.active and template.active,
                "sale_ok": template.sale_ok,
                "purchase_ok": template.purchase_ok,
                "is_storable": template.is_storable if "is_storable" in fields_t else False,
                "allow_out_of_stock_order": (
                    template.allow_out_of_stock_order
                    if "allow_out_of_stock_order" in fields_t else False
                ),
            },
            "logistics": {
                "weight": product.weight if "weight" in fields_v else 0.0,
                "volume": product.volume if "volume" in fields_v else 0.0,
            },
            "website": {
                "published": bool(template.is_published) if "is_published" in fields_t else False,
                "public_categories": product._cc_textile_tablet_refs(
                    template.public_categ_ids if "public_categ_ids" in fields_t
                    else self.env["product.category"].browse()
                ),
            },
            # The B2B gate. Empty lists mean "no restriction" — worth showing,
            # because a stray restriction here is exactly what makes a product
            # unscannable and invisible in the shop.
            "visibility": {
                "customer_types": product._cc_textile_tablet_refs(
                    template.cc_textile_visible_customer_type_ids
                    if "cc_textile_visible_customer_type_ids" in fields_t
                    else self.env["product.category"].browse()
                ),
                "states": product._cc_textile_tablet_refs(
                    template.cc_textile_visible_state_ids
                    if "cc_textile_visible_state_ids" in fields_t
                    else self.env["res.country.state"].browse()
                ),
                "country": product._cc_textile_tablet_ref(
                    template.cc_textile_visibility_country_id
                    if "cc_textile_visibility_country_id" in fields_t else False
                ),
            },
            "design_family": product._cc_textile_tablet_ref(
                template.cc_textile_design_family_id
                if "cc_textile_design_family_id" in fields_t else False
            ),
            "taxes": product._cc_textile_tablet_refs(template.taxes_id),
            "contents": contents,
            "used_in": used_in,
            "can_edit": product._cc_textile_tablet_can_edit(),
            "locked": sorted(LOCKED_KEYS),
        }

    # ------------------------------------------------------------------
    # Picker options for the edit form
    # ------------------------------------------------------------------
    @api.model
    def cc_textile_tablet_product_form_options(self, country_id=False):
        env = self.env
        states = env["res.country.state"].browse()
        if country_id:
            states = env["res.country.state"].search(
                [("country_id", "=", int(country_id))], limit=200
            )
        customer_types = env["product.category"].browse()
        if "cc.textile.customer.type" in env:
            customer_types = env["cc.textile.customer.type"].search([("active", "=", True)])
        public_categories = env["product.category"].browse()
        if "product.public.category" in env:
            public_categories = env["product.public.category"].search([], limit=200)
        return {
            "categories": self._cc_textile_tablet_refs(
                env["product.category"].search([], limit=300, order="complete_name")
            ),
            "public_categories": self._cc_textile_tablet_refs(public_categories),
            "customer_types": self._cc_textile_tablet_refs(customer_types),
            "countries": self._cc_textile_tablet_refs(
                env["res.country"].search([], limit=300)
            ),
            "states": self._cc_textile_tablet_refs(states),
        }

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_tablet_coerce(self, key, value):
        """Turn a JSON value into something the ORM accepts for this field."""
        if key in ("public_categ_ids", "cc_textile_visible_customer_type_ids",
                   "cc_textile_visible_state_ids"):
            return [(6, 0, [int(v) for v in (value or [])])]
        if key in ("categ_id", "cc_textile_visibility_country_id"):
            return int(value) if value else False
        if key in ("list_price", "standard_price", "weight", "volume"):
            return float(value or 0.0)
        if key in ("sale_ok", "purchase_ok", "is_published", "active"):
            return bool(value)
        if key in ("name", "default_code", "barcode", "description_sale"):
            text = (value or "").strip()
            return text or False
        return value

    @api.model
    def cc_textile_tablet_product_update(self, product_id, values):
        """Apply the phone's edits, ignoring anything not on the whitelist."""
        product = self.browse(product_id).exists()
        if not product:
            raise UserError(_("Product not found."))
        product.ensure_one()
        values = values or {}
        template = product.product_tmpl_id

        if "name" in values and not (values.get("name") or "").strip():
            raise UserError(_("A product needs a name."))

        # A duplicate barcode breaks scanning silently, so refuse it up front
        # rather than letting the SQL constraint surface as a 500.
        if "barcode" in values:
            barcode = (values.get("barcode") or "").strip()
            if barcode:
                clash = self.search([("barcode", "=", barcode), ("id", "!=", product.id)], limit=1)
                if clash:
                    raise UserError(_(
                        "Barcode %(code)s is already used by %(product)s.",
                        code=barcode, product=clash.display_name,
                    ))

        template_vals, variant_vals = {}, {}
        for key, value in values.items():
            if key in EDITABLE_TEMPLATE_FIELDS and key in template._fields:
                template_vals[key] = self._cc_textile_tablet_coerce(key, value)
            elif key in EDITABLE_VARIANT_FIELDS and key in product._fields:
                variant_vals[key] = self._cc_textile_tablet_coerce(key, value)

        if template_vals:
            template.write(template_vals)
        if variant_vals:
            product.write(variant_vals)
        # `name` lives on the template; keep the kit wrapper's label in step so
        # the builder and the product page never disagree.
        if "name" in template_vals:
            kit = product._cc_textile_tablet_kit()
            if kit and kit.name != template_vals["name"]:
                kit.name = template_vals["name"]

        # Photos: reuse the composer's writer so a product edited here ends up
        # identical to one built by the wizard.
        if values.get("images_touched"):
            composer = self.env["cc.textile.bundle.composer"]
            images = composer._cc_textile_composer_decode_images(values.get("images") or [])
            composer._cc_textile_composer_replace_images(product)
            composer._cc_textile_composer_write_images(product, images)

        # Customer-type prices: managed pricelist rules, same as the composer.
        ct_prices = values.get("customer_type_prices")
        if ct_prices and hasattr(product, "_cc_textile_apply_customer_type_price"):
            for raw_id, raw_price in ct_prices.items():
                customer_type = self.env["cc.textile.customer.type"].browse(int(raw_id)).exists()
                if not customer_type or not customer_type.pricelist_id:
                    continue
                try:
                    price = float(raw_price)
                except (TypeError, ValueError):
                    continue
                if price < 0:
                    continue
                product._cc_textile_apply_customer_type_price(customer_type, price)

        return product.cc_textile_tablet_product_detail(product.id)
