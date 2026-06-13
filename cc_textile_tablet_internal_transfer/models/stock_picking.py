from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    # ── Bootstrap ────────────────────────────────────────────────────────────

    @api.model
    def cc_textile_tablet_transfer_bootstrap(self):
        locations = self.env["stock.location"].search(
            [
                ("usage", "=", "internal"),
                ("active", "=", True),
                "|",
                ("company_id", "=", self.env.company.id),
                ("company_id", "=", False),
            ],
            order="complete_name",
        )
        return {
            "user": {
                "name": self.env.user.name,
                "company": self.env.company.display_name,
            },
            "locations": [
                self._cc_transfer_location_payload(loc) for loc in locations
            ],
            # Reuse the sales tablet's populated-category tree (hides empty
            # categories, supports sub-category drill-down).
            "categories": self.env["sale.order"]._cc_textile_tablet_populated_categories(),
        }

    # ── Product search & barcode ──────────────────────────────────────────────

    @api.model
    def cc_textile_tablet_transfer_search_products(
        self, source_location_id, query="", category_id=False, limit=30
    ):
        # Same domain logic as sales tablet: show regular products + set combo products,
        # exclude plain combo products and kit/option templates
        domain = [
            ("active", "=", True),
            ("product_tmpl_id.cc_textile_set_option_id", "=", False),
            "|",
            ("type", "!=", "combo"),
            ("product_tmpl_id.cc_textile_set_id", "!=", False),
        ]
        query = (query or "").strip()
        if query:
            domain += ["|", ("name", "ilike", query), ("default_code", "ilike", query)]
        if category_id:
            domain += [("categ_id", "child_of", int(category_id))]
        products = self.env["product.product"].search(domain, limit=limit, order="name")

        # Group by template — same pattern as sales tablet
        template_groups = defaultdict(list)
        for product in products:
            template_groups[product.product_tmpl_id.id].append(product)

        result = []
        for variants in template_groups.values():
            if len(variants) == 1:
                result.append(self._cc_transfer_product_payload(variants[0], source_location_id))
            else:
                representative = variants[0]
                payload = self._cc_transfer_product_payload(representative, source_location_id)
                any_available = any(
                    self._cc_transfer_location_qty(v, source_location_id) > 0
                    for v in variants
                ) if source_location_id else any(v.qty_available > 0 for v in variants)
                payload["has_variants"] = True
                payload["variant_count"] = len(variants)
                payload["name"] = representative.product_tmpl_id.name
                payload["default_code"] = ""
                payload["is_available"] = any_available
                result.append(payload)

        return sorted(result, key=lambda p: p["name"])

    @api.model
    def cc_textile_tablet_transfer_get_variant_data(self, source_location_id, product_tmpl_id):
        template = (
            self.env["product.template"].browse(int(product_tmpl_id or 0)).exists()
        )
        if not template:
            raise UserError(_("Product template not found."))

        variants = template.product_variant_ids.filtered(
            lambda v: v.active and v.type in ("consu", "product")
        )

        # Build attribute filter structure
        attr_map = {}
        for variant in variants:
            for ptav in variant.product_template_attribute_value_ids:
                attr = ptav.attribute_id
                av = ptav.product_attribute_value_id
                if attr.id not in attr_map:
                    attr_map[attr.id] = {"id": attr.id, "name": attr.name, "values": {}}
                attr_map[attr.id]["values"][av.id] = {
                    "id": av.id,
                    "name": av.name,
                    "html_color": av.html_color or False,
                }

        attributes = [
            {**a, "values": list(a["values"].values())}
            for a in attr_map.values()
        ]

        # Build variant rows
        variant_rows = []
        for variant in variants:
            available_qty = (
                self._cc_transfer_location_qty(variant, source_location_id)
                if source_location_id
                else variant.qty_available
            )
            key = {
                str(ptav.attribute_id.id): ptav.product_attribute_value_id.id
                for ptav in variant.product_template_attribute_value_ids
            }
            variant_rows.append({
                "id": variant.id,
                "name": variant.with_context(display_default_code=False).display_name,
                "default_code": variant.default_code or "",
                "key": key,
                "available_qty": available_qty,
                "is_available": available_qty > 0,
                "uom_name": variant.uom_id.name or "",
            })

        return {
            "template_id": template.id,
            "template_name": template.name,
            "attributes": attributes,
            "variants": variant_rows,
        }

    @api.model
    def cc_textile_tablet_transfer_scan_barcode(self, source_location_id, barcode):
        barcode = (barcode or "").strip()
        if not barcode:
            raise UserError(_("Scan or enter a barcode first."))
        product = self.env["product.product"].search(
            [("barcode", "=", barcode), ("active", "=", True)], limit=1
        )
        if not product:
            raise UserError(_("No product found for barcode %s.", barcode))
        return self._cc_transfer_product_payload(product, source_location_id)

    @api.model
    def cc_textile_tablet_transfer_get_set_data(self, source_location_id, product_id):
        product = (
            self.env["product.product"].browse(int(product_id or 0)).exists()
        )
        if not product:
            raise UserError(_("Product not found."))
        textile_set = product.product_tmpl_id.cc_textile_set_id
        if not textile_set:
            raise UserError(_("This product is not a textile set."))

        # Build attribute filters from kit product variants
        attr_map = {}
        options_data = []
        for option in textile_set.option_ids:
            kit_product = option.product_id
            if not kit_product or not kit_product.active:
                continue
            available_qty = (
                self._cc_transfer_location_qty(kit_product, source_location_id)
                if source_location_id
                else kit_product.qty_available
            )
            key = {
                str(ptav.attribute_id.id): ptav.product_attribute_value_id.id
                for ptav in kit_product.product_template_attribute_value_ids
            }
            for ptav in kit_product.product_template_attribute_value_ids:
                attr = ptav.attribute_id
                av = ptav.product_attribute_value_id
                if attr.id not in attr_map:
                    attr_map[attr.id] = {"id": attr.id, "name": attr.name, "values": {}}
                attr_map[attr.id]["values"][av.id] = {
                    "id": av.id,
                    "name": av.name,
                    "html_color": av.html_color or False,
                }
            options_data.append({
                "id": option.id,
                "product_id": kit_product.id,
                "name": option.name or kit_product.with_context(display_default_code=False).display_name,
                "default_code": kit_product.default_code or "",
                "key": key,
                "available_qty": available_qty,
                "is_available": available_qty > 0,
                "uom_name": kit_product.uom_id.name or "",
            })

        attributes = [
            {**a, "values": list(a["values"].values())}
            for a in attr_map.values()
        ]

        return {
            "set_id": textile_set.id,
            "template_name": product.product_tmpl_id.name,
            "attributes": attributes,
            "variants": options_data,
        }

    # ── Create transfer ───────────────────────────────────────────────────────

    @api.model
    def cc_textile_tablet_transfer_create(self, values):
        values = values or {}
        src_loc = (
            self.env["stock.location"]
            .browse(int(values.get("src_location_id") or 0))
            .exists()
        )
        dest_loc = (
            self.env["stock.location"]
            .browse(int(values.get("dest_location_id") or 0))
            .exists()
        )
        if not src_loc or not dest_loc:
            raise UserError(_("Select source and destination locations."))
        if src_loc == dest_loc:
            raise UserError(_("Source and destination locations must be different."))

        lines = values.get("lines") or []
        if not lines:
            raise UserError(_("Add at least one product before submitting."))

        picking_type = self._cc_transfer_find_picking_type(src_loc)
        if not picking_type:
            raise UserError(
                _("No internal operation type found. Please configure one in Inventory settings.")
            )

        picking = self.env["stock.picking"].with_company(
            picking_type.company_id or self.env.company
        ).create(
            {
                "picking_type_id": picking_type.id,
                "location_id": src_loc.id,
                "location_dest_id": dest_loc.id,
                "origin": _("Tablet Internal Transfer"),
                "note": (values.get("note") or "").strip(),
            }
        )

        for line in lines:
            product = (
                self.env["product.product"]
                .browse(int(line.get("product_id") or 0))
                .exists()
            )
            if not product:
                raise UserError(_("One of the transfer lines has an invalid product."))
            qty = float(line.get("quantity") or 0)
            if qty <= 0:
                raise UserError(
                    _("Quantity for %s must be greater than zero.", product.display_name)
                )
            if product.is_storable:
                available = self._cc_transfer_location_qty(product, src_loc.id)
                if qty > available:
                    raise UserError(
                        _(
                            "Cannot transfer %(qty)s of %(product)s — only %(available)s available in %(location)s.",
                            qty=qty,
                            product=product.display_name,
                            available=available,
                            location=src_loc.display_name,
                        )
                    )
            self.env["stock.move"].create(
                {
                    "picking_id": picking.id,
                    "product_id": product.id,
                    "product_uom_qty": qty,
                    "product_uom": product.uom_id.id,
                    "location_id": src_loc.id,
                    "location_dest_id": dest_loc.id,
                }
            )

        picking.action_confirm()
        for move in picking.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        ):
            move.quantity = move.product_uom_qty
        picking.with_context(skip_backorder=True).button_validate()

        return self._cc_transfer_payload(picking)

    # ── List & detail ─────────────────────────────────────────────────────────

    @api.model
    def cc_textile_tablet_transfer_get_kpis(self):
        base = [
            ("picking_type_code", "=", "internal"),
            ("company_id", "=", self.env.company.id),
        ]
        Picking = self.env["stock.picking"]
        return {
            "total": Picking.search_count(base),
            "ready": Picking.search_count(
                base + [("state", "in", ("assigned", "confirmed"))]
            ),
            "done": Picking.search_count(base + [("state", "=", "done")]),
            "cancelled": Picking.search_count(base + [("state", "=", "cancel")]),
        }

    @api.model
    def cc_textile_tablet_transfer_search(
        self, query="", status_filter=None, limit=20, offset=0
    ):
        domain = [
            ("picking_type_code", "=", "internal"),
            ("company_id", "=", self.env.company.id),
        ]
        state_map = {
            "ready": ("assigned", "confirmed"),
            "done": ("done",),
            "cancelled": ("cancel",),
        }
        if status_filter and status_filter in state_map:
            domain += [("state", "in", state_map[status_filter])]

        query = (query or "").strip()
        if query:
            domain += [
                "|",
                ("name", "ilike", query),
                "|",
                ("location_id.complete_name", "ilike", query),
                ("location_dest_id.complete_name", "ilike", query),
            ]

        total = self.env["stock.picking"].search_count(domain)
        pickings = self.env["stock.picking"].search(
            domain, limit=limit + 1, offset=offset, order="id desc"
        )
        has_more = len(pickings) > limit
        return {
            "transfers": [
                self._cc_transfer_list_payload(p) for p in pickings[:limit]
            ],
            "has_more": has_more,
            "total": total,
        }

    @api.model
    def cc_textile_tablet_transfer_get(self, picking_id):
        picking = self.env["stock.picking"].browse(int(picking_id or 0)).exists()
        if not picking:
            raise UserError(_("Transfer not found."))
        return self._cc_transfer_payload(picking)

    # ── Edit / validate / cancel ──────────────────────────────────────────────

    @api.model
    def cc_textile_tablet_transfer_update(self, picking_id, lines, note=""):
        picking = self.env["stock.picking"].browse(int(picking_id or 0)).exists()
        if not picking:
            raise UserError(_("Transfer not found."))
        if picking.state in ("done", "cancel"):
            raise UserError(
                _("Cannot edit a transfer that is already %s.", picking.state)
            )
        lines = lines or []
        if not lines:
            raise UserError(_("Add at least one product before saving."))

        picking.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        ).unlink()

        for line in lines:
            product = (
                self.env["product.product"]
                .browse(int(line.get("product_id") or 0))
                .exists()
            )
            if not product:
                raise UserError(_("One of the lines has an invalid product."))
            qty = float(line.get("quantity") or 0)
            if qty <= 0:
                raise UserError(
                    _("Quantity for %s must be greater than zero.", product.display_name)
                )
            self.env["stock.move"].create(
                {
                    "picking_id": picking.id,
                    "product_id": product.id,
                    "product_uom_qty": qty,
                    "product_uom": product.uom_id.id,
                    "location_id": picking.location_id.id,
                    "location_dest_id": picking.location_dest_id.id,
                }
            )

        picking.note = (note or "").strip()
        picking.action_confirm()
        return self._cc_transfer_payload(picking)

    @api.model
    def cc_textile_tablet_transfer_validate(self, picking_id):
        picking = self.env["stock.picking"].browse(int(picking_id or 0)).exists()
        if not picking:
            raise UserError(_("Transfer not found."))
        if picking.state == "done":
            raise UserError(_("Transfer is already validated."))
        if picking.state == "cancel":
            raise UserError(_("Cannot validate a cancelled transfer."))

        for move in picking.move_ids.filtered(
            lambda m: m.state not in ("done", "cancel")
        ):
            move.quantity = move.product_uom_qty
        picking.with_context(skip_backorder=True).button_validate()
        return self._cc_transfer_payload(picking)

    @api.model
    def cc_textile_tablet_transfer_cancel(self, picking_id):
        picking = self.env["stock.picking"].browse(int(picking_id or 0)).exists()
        if not picking:
            raise UserError(_("Transfer not found."))
        if picking.state == "done":
            raise UserError(_("Cannot cancel a completed transfer."))
        picking.action_cancel()
        return self._cc_transfer_payload(picking)

    # ── Payload helpers ───────────────────────────────────────────────────────

    def _cc_transfer_find_picking_type(self, src_location):
        # Prefer the internal type of the warehouse that owns the source location
        warehouse = src_location.warehouse_id
        if warehouse and warehouse.int_type_id:
            return warehouse.int_type_id
        # Fall back: any active internal picking type for this company
        return self.env["stock.picking.type"].search(
            [
                ("code", "=", "internal"),
                ("active", "=", True),
                ("company_id", "=", self.env.company.id),
            ],
            limit=1,
        )

    def _cc_transfer_location_payload(self, loc):
        return {
            "id": loc.id,
            "name": loc.display_name,
            "complete_name": loc.complete_name or loc.display_name,
            "warehouse_name": loc.warehouse_id.display_name if loc.warehouse_id else "",
        }

    def _cc_transfer_location_qty(self, product, location_id):
        """On-hand minus reserved at EXACTLY this location (children excluded).

        ``qty_available`` with a ``location`` context sums child locations too
        (a warehouse's stock location includes its sub-locations). For a transfer
        we can only move what is physically in the chosen location, so we read
        stock.quant directly for that exact location.
        """
        if not product or not location_id:
            return 0.0
        quants = self.env["stock.quant"].search([
            ("product_id", "=", product.id),
            ("location_id", "=", int(location_id)),
        ])
        return sum(quant.quantity - quant.reserved_quantity for quant in quants)

    def _cc_transfer_product_payload(self, product, source_location_id=False):
        textile_set = product.product_tmpl_id.cc_textile_set_id
        is_set = bool(textile_set)
        if is_set:
            # Combo products have no stock themselves; availability checked per option in popup
            available_qty = 0.0
            is_available = True  # Allow selection; popup shows per-option availability
        elif source_location_id:
            available_qty = self._cc_transfer_location_qty(product, source_location_id)
            is_available = available_qty > 0
        else:
            available_qty = product.qty_available
            is_available = available_qty > 0
        return {
            "id": product.id,
            "template_id": product.product_tmpl_id.id,
            "name": product.with_context(display_default_code=False).display_name,
            "default_code": product.default_code or "",
            "barcode": product.barcode or "",
            "uom_name": product.uom_id.name or "",
            "category_id": product.categ_id.id if product.categ_id else False,
            "category": product.categ_id.display_name if product.categ_id else "",
            "available_qty": available_qty,
            "is_available": is_available,
            "has_variants": False,
            "variant_count": 1,
            "is_set": is_set,
            "set_id": textile_set.id if textile_set else False,
        }

    def _cc_transfer_state_label(self, picking):
        state_labels = {
            "draft": _("Draft"),
            "waiting": _("Waiting"),
            "confirmed": _("Ready"),
            "assigned": _("Ready"),
            "done": _("Done"),
            "cancel": _("Cancelled"),
        }
        return state_labels.get(picking.state, picking.state)

    def _cc_transfer_list_payload(self, picking):
        total_qty = sum(picking.move_ids.mapped("product_uom_qty"))
        return {
            "id": picking.id,
            "name": picking.name,
            "state": picking.state,
            "state_label": self._cc_transfer_state_label(picking),
            "src_location": picking.location_id.display_name,
            "dest_location": picking.location_dest_id.display_name,
            "line_count": len(picking.move_ids),
            "total_qty": total_qty,
            "date": fields.Datetime.to_string(picking.scheduled_date or picking.create_date),
        }

    def _cc_transfer_payload(self, picking):
        lines = []
        for move in picking.move_ids.filtered(lambda m: m.state != "cancel"):
            lines.append(
                {
                    "id": move.id,
                    "product_id": move.product_id.id,
                    "name": move.product_id.display_name,
                    "default_code": move.product_id.default_code or "",
                    "uom_name": move.product_uom.name or "",
                    "quantity": move.product_uom_qty,
                }
            )
        return {
            "id": picking.id,
            "name": picking.name,
            "state": picking.state,
            "state_label": self._cc_transfer_state_label(picking),
            "can_edit": picking.state in ("draft", "waiting", "confirmed", "assigned"),
            "can_validate": picking.state in ("confirmed", "assigned"),
            "can_cancel": picking.state not in ("done", "cancel"),
            "src_location": picking.location_id.display_name,
            "src_location_id": picking.location_id.id,
            "dest_location": picking.location_dest_id.display_name,
            "dest_location_id": picking.location_dest_id.id,
            "created_by": picking.create_uid.name or "",
            "date": fields.Datetime.to_string(picking.scheduled_date or picking.create_date),
            "note": picking.note or "",
            "lines": lines,
            "total_qty": sum(m["quantity"] for m in lines),
        }
