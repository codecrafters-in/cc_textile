from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProductProduct(models.Model):
    """Read-only product detail for the tablet's Inventory screen.

    The composer collects far more per product than the old screen showed --
    customer-type prices, a photo gallery, the bundle/set/garment relationship,
    kit-aware stock, website state. This returns all of it in ONE call so the
    mobile detail page is a single round trip instead of a dozen search_reads,
    and so the phone needs no knowledge of how kits are modelled.

    Nothing here writes: it is deliberately a reader, and every optional field is
    guarded so the method still answers when a satellite module is uninstalled.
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
    def _cc_textile_tablet_image_uris(self, record, limit=8):
        """Cover first, then the gallery in sequence, as data URIs."""
        uris = []
        if record.image_512:
            uris.append("data:image/jpeg;base64,%s" % record.image_512.decode())
        if record._name == "product.product":
            extra = record.product_variant_image_ids
        else:
            extra = record.product_template_image_ids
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
            pricelist = customer_type.pricelist_id
            try:
                price = pricelist._get_product_price(self, 1.0)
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

    # ------------------------------------------------------------------
    # The RPC
    # ------------------------------------------------------------------
    @api.model
    def cc_textile_tablet_product_detail(self, product_id):
        product = self.browse(product_id).exists()
        if not product:
            raise UserError(_("Product not found."))
        product.ensure_one()
        template = product.product_tmpl_id
        kit = product._cc_textile_tablet_kit()

        attributes = [
            {"name": value.attribute_id.display_name, "value": value.name}
            for value in product.product_template_attribute_value_ids
        ]

        # One level down: a bundle's sets, a set's garments.
        contents = []
        for line in kit.line_ids.sorted(lambda l: (l.sequence, l.id)) if kit else []:
            child = line.product_id
            child_kit = child.product_tmpl_id.cc_textile_bundle_id \
                if "cc_textile_bundle_id" in child.product_tmpl_id._fields \
                else self.env["cc.textile.bundle"]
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

        published = False
        if "is_published" in template._fields:
            published = bool(template.is_published)
        public_categs = []
        if "public_categ_ids" in template._fields:
            public_categs = template.public_categ_ids.mapped("display_name")

        sellable = False
        if "cc_textile_sellable_qty" in template._fields \
                and "cc_textile_show_kit_forecast" in template._fields \
                and template.cc_textile_show_kit_forecast:
            sellable = template.cc_textile_sellable_qty

        return {
            "id": product.id,
            "template_id": template.id,
            "name": product.display_name,
            "template_name": template.name,
            "default_code": product.default_code or "",
            "barcode": product.barcode or "",
            "category": template.categ_id.display_name or "",
            "uom": product.uom_id.display_name or "",
            "type": product.type,
            "attributes": attributes,
            # False for a plain garment, else "bundle" / "set".
            "kind": kit.kind or False,
            "kit_code": kit.code or "",
            "images": product._cc_textile_tablet_image_uris(product) or
                      product._cc_textile_tablet_image_uris(template),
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
            "website": {"published": published, "public_categories": public_categs},
            "contents": contents,
            "used_in": used_in,
        }
