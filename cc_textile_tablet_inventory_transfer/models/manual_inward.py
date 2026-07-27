import base64
import json

from odoo import _, api, Command, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain


OFFICE_GROUP = "cc_textile_tablet_inventory_transfer.group_manual_inward_office"
OFFICE_LINE_FIELDS = {
    "mapped_product_id",
    "mapped_quantity",
    "mapped_uom_id",
    "verification_attachment_ids",
    "purchase_line_id",
    "stock_move_id",
}
PROTECTED_INWARD_WRITE_FIELDS = {
    "state",
    "stock_reference_id",
    "purchase_order_id",
    "direct_receipt_id",
}


def _extract_attr_ids(values):
    """Extract integer IDs from a list that may contain plain ints or dicts with an 'id' key.
    JS sends objects {id, name, html_color} from staged items; plain ints from direct ID lists."""
    ids = []
    for v in values or []:
        if not v:
            continue
        ids.append(int(v["id"] if isinstance(v, dict) else v))
    return ids


class ResPartner(models.Model):
    _inherit = "res.partner"

    cc_manual_inward_tablet_vendor = fields.Boolean(
        string="Created from Tablet Inward",
        copy=False,
    )


class TextileManualInward(models.Model):
    _name = "cc.textile.manual.inward"
    _description = "Manual Inward Reference"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "create_date desc, id desc"

    name = fields.Char(
        default=lambda self: _("New"),
        copy=False,
        index="trigram",
        readonly=True,
        tracking=True,
    )
    vendor_id = fields.Many2one(
        "res.partner",
        string="Vendor",
        domain=[("supplier_rank", ">", 0)],
        tracking=True,
    )
    company_id = fields.Many2one(
        "res.company",
        default=lambda self: self.env.company,
        required=True,
        readonly=True,
    )
    warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Warehouse",
        default=lambda self: self._default_warehouse_id(),
        domain="[('company_id', '=', company_id)]",
        check_company=True,
        tracking=True,
    )
    user_id = fields.Many2one(
        "res.users",
        string="Entered By",
        default=lambda self: self.env.user,
        readonly=True,
        tracking=True,
    )
    date = fields.Datetime(default=fields.Datetime.now, readonly=True, tracking=True)
    note = fields.Text()
    tablet_token = fields.Char(copy=False, index=True, readonly=True)
    source_is_tablet = fields.Boolean(string="Created from Tablet", readonly=True, copy=False)
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("submitted", "Submitted"),
            ("mapped", "Mapped"),
            ("po_created", "PO Created"),
            ("receipt_created", "Receipt Created"),
            ("done", "Office Processed"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        copy=False,
        tracking=True,
    )
    line_ids = fields.One2many(
        "cc.textile.manual.inward.line",
        "inward_id",
        string="Manual Items",
        copy=True,
    )
    stock_reference_id = fields.Many2one(
        "stock.reference",
        string="Stock Reference",
        copy=False,
        readonly=True,
    )
    purchase_order_id = fields.Many2one(
        "purchase.order",
        string="Purchase Order",
        copy=False,
        readonly=True,
        check_company=True,
    )
    direct_receipt_id = fields.Many2one(
        "stock.picking",
        string="Direct Receipt",
        copy=False,
        readonly=True,
        check_company=True,
    )
    receipt_ids = fields.Many2many(
        "stock.picking",
        compute="_compute_receipt_ids",
        string="Receipts",
    )
    sale_order_id = fields.Many2one(
        "sale.order",
        string="Related Sale Order",
        copy=False,
        index=True,
    )
    line_count = fields.Integer(compute="_compute_counts")
    source_photo_count = fields.Integer(compute="_compute_counts")
    verification_photo_count = fields.Integer(compute="_compute_counts")
    receipt_count = fields.Integer(compute="_compute_counts")
    purchase_order_count = fields.Integer(compute="_compute_counts")
    mapped_line_count = fields.Integer(compute="_compute_counts")
    total_quantity = fields.Float(compute="_compute_counts", digits="Product Unit")
    revision_ids = fields.One2many(
        "cc.textile.manual.inward.revision",
        "inward_id",
        string="Revisions",
        readonly=True,
    )
    revision_count = fields.Integer(compute="_compute_revision_count")
    is_updated = fields.Boolean(compute="_compute_is_updated", store=True)

    _tablet_token_unique = models.Constraint(
        "unique(tablet_token)",
        "Tablet submissions must be unique.",
    )

    @api.model
    def _default_warehouse_id(self):
        return self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)],
            limit=1,
        )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("warehouse_id") and not vals.get("company_id"):
                vals["company_id"] = self.env["stock.warehouse"].browse(vals["warehouse_id"]).company_id.id
        records = super().create(vals_list)
        # Numbered after the insert so the reference comes from the record's own
        # company rather than whichever company the tablet user is logged into.
        sequence = self.env["ir.sequence"].sudo()
        for record in records:
            if record.name in (False, _("New"), "New", "/"):
                record.name = (
                    sequence.with_company(record.company_id).next_by_code(
                        "cc.textile.manual.inward"
                    )
                    or _("New")
                )
        return records

    def write(self, vals):
        if (
            not self.env.context.get("cc_manual_inward_internal_write")
            and PROTECTED_INWARD_WRITE_FIELDS & set(vals)
        ):
            self._check_office_processing_access()
        return super().write(vals)

    @api.depends("purchase_order_id.picking_ids", "direct_receipt_id")
    def _compute_receipt_ids(self):
        for inward in self:
            inward.receipt_ids = inward.purchase_order_id.picking_ids | inward.direct_receipt_id

    @api.depends(
        "line_ids",
        "line_ids.quantity",
        "line_ids.mapped_product_id",
        "line_ids.mapped_quantity",
        "line_ids.mapped_uom_id",
        "line_ids.source_attachment_ids",
        "line_ids.verification_attachment_ids",
        "purchase_order_id",
        "receipt_ids",
    )
    def _compute_counts(self):
        for inward in self:
            inward.line_count = len(inward.line_ids)
            inward.source_photo_count = sum(len(line.source_attachment_ids) for line in inward.line_ids)
            inward.verification_photo_count = sum(
                len(line.verification_attachment_ids) for line in inward.line_ids
            )
            inward.mapped_line_count = len(inward.line_ids.filtered("is_mapped"))
            inward.total_quantity = sum(inward.line_ids.mapped("quantity"))
            inward.purchase_order_count = 1 if inward.purchase_order_id else 0
            inward.receipt_count = len(inward.receipt_ids)

    @api.depends("revision_ids")
    def _compute_revision_count(self):
        for inward in self:
            inward.revision_count = len(inward.revision_ids)

    @api.depends("revision_ids")
    def _compute_is_updated(self):
        for inward in self:
            inward.is_updated = bool(inward.revision_ids)

    def action_submit(self):
        for inward in self:
            inward._check_can_submit()
            inward._ensure_stock_reference()
            inward.with_context(cc_manual_inward_internal_write=True).state = "submitted"
            inward._schedule_office_activity()
            inward.message_post(
                body=_("Manual inward reference submitted for office processing."),
                subtype_xmlid="mail.mt_note",
            )
        return True

    def action_cancel(self):
        self._check_manager_access()
        self.with_context(cc_manual_inward_internal_write=True).write({"state": "cancelled"})

    def action_mark_mapped(self):
        self._check_office_processing_access()
        for inward in self:
            inward._ensure_ready_for_office_document(require_processing_state=True)
            inward.with_context(cc_manual_inward_internal_write=True).state = "mapped"
        return True

    def action_create_purchase_order(self):
        self.ensure_one()
        if self.purchase_order_id:
            return self.action_view_purchase_order()
        self._check_office_processing_access()
        self._ensure_ready_for_office_document(require_processing_state=True)
        self._ensure_stock_reference()

        picking_type = self._incoming_picking_type()
        purchase_order = self.env["purchase.order"].with_company(self.company_id).create({
            "partner_id": self.vendor_id.id,
            "company_id": self.company_id.id,
            "picking_type_id": picking_type.id,
            "origin": self.name,
            "reference_ids": [Command.link(self.stock_reference_id.id)],
        })

        purchase_lines = self.env["purchase.order.line"]
        for line in self.line_ids:
            values = purchase_lines._prepare_purchase_order_line(
                line.mapped_product_id,
                line.mapped_quantity,
                line.mapped_uom_id,
                self.company_id,
                self.vendor_id,
                purchase_order,
            )
            values["order_id"] = purchase_order.id
            if line.description and line.description not in values.get("name", ""):
                values["name"] = _("%(product)s\nManual entry: %(description)s", product=values["name"], description=line.description)
            purchase_line = purchase_lines.create(values)
            line.purchase_line_id = purchase_line.id

        self.with_context(cc_manual_inward_internal_write=True).write({
            "purchase_order_id": purchase_order.id,
            "state": "po_created",
        })
        self.message_post(
            body=_("Purchase order %(po)s was created from this manual inward reference.", po=purchase_order._get_html_link()),
            subtype_xmlid="mail.mt_note",
        )
        return self.action_view_purchase_order()

    def action_create_direct_receipt(self):
        self.ensure_one()
        if self.direct_receipt_id:
            return self.action_view_receipts()
        self._check_office_processing_access()
        self._ensure_ready_for_office_document(require_processing_state=True)
        self._ensure_stock_reference()

        picking_type = self._incoming_picking_type()
        vendor_location = self.vendor_id.property_stock_supplier
        if not vendor_location:
            raise UserError(_("Set a Vendor Location on %(vendor)s before creating a receipt.", vendor=self.vendor_id.display_name))
        location_dest = picking_type.default_location_dest_id
        if not location_dest:
            raise UserError(_("Configure a destination location on %(operation)s.", operation=picking_type.display_name))

        picking = self.env["stock.picking"].with_company(self.company_id).create({
            "partner_id": self.vendor_id.id,
            "picking_type_id": picking_type.id,
            "location_id": vendor_location.id,
            "location_dest_id": location_dest.id,
            "origin": self.name,
        })
        StockMove = self.env["stock.move"].with_company(self.company_id)
        for line in self.line_ids:
            move_values = line._prepare_direct_receipt_move_values(
                picking_type,
                vendor_location,
                location_dest,
                self.stock_reference_id,
            )
            move_values["picking_id"] = picking.id
            move = StockMove.create(move_values)
            line.stock_move_id = move.id
        picking.move_ids._action_confirm(merge=False)
        picking.move_ids.filtered(lambda move: move.state not in ("draft", "cancel", "done"))._trigger_scheduler()
        self.with_context(cc_manual_inward_internal_write=True).write({
            "direct_receipt_id": picking.id,
            "state": "receipt_created",
        })
        self.message_post(
            body=_("Receipt %(receipt)s was created from this manual inward reference.", receipt=picking._get_html_link()),
            subtype_xmlid="mail.mt_note",
        )
        return self.action_view_receipts()

    def action_mark_done(self):
        self._check_office_processing_access()
        for inward in self:
            inward._ensure_ready_for_office_document()
            if inward.state not in ("po_created", "receipt_created"):
                raise UserError(_("Only processed references can be marked office processed."))
            if not inward.purchase_order_id and not inward.direct_receipt_id:
                raise UserError(_("Create a purchase order or receipt before marking the reference office processed."))
            missing_verification = inward.line_ids.filtered(lambda line: not line.verification_attachment_ids)
            if missing_verification:
                raise UserError(_("Upload an office verification photo for every line before closing this reference."))
            inward.with_context(cc_manual_inward_internal_write=True).state = "done"
            inward.message_post(
                body=_("Manual inward reference marked office processed."),
                subtype_xmlid="mail.mt_note",
            )
        return True

    def action_view_purchase_order(self):
        self.ensure_one()
        if not self.purchase_order_id:
            raise UserError(_("No purchase order has been created for this reference."))
        return {
            "type": "ir.actions.act_window",
            "name": self.purchase_order_id.display_name,
            "res_model": "purchase.order",
            "res_id": self.purchase_order_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def action_view_receipts(self):
        self.ensure_one()
        receipts = self.receipt_ids
        if not receipts:
            raise UserError(_("No receipt has been created for this reference."))
        action = self.env["ir.actions.actions"]._for_xml_id("stock.action_picking_tree_all")
        action["domain"] = [("id", "in", receipts.ids)]
        action["context"] = {
            "default_partner_id": self.vendor_id.id,
            "default_origin": self.name,
            "default_picking_type_id": self._incoming_picking_type().id,
        }
        if len(receipts) == 1:
            action["views"] = [(self.env.ref("stock.view_picking_form").id, "form")]
            action["res_id"] = receipts.id
        return action

    def action_view_stock_reference(self):
        self.ensure_one()
        if not self.stock_reference_id:
            raise UserError(_("No stock reference has been created yet."))
        return {
            "type": "ir.actions.act_window",
            "name": self.stock_reference_id.display_name,
            "res_model": "stock.reference",
            "res_id": self.stock_reference_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def _check_can_submit(self):
        self.ensure_one()
        if self.state != "draft":
            raise UserError(_("Only draft references can be submitted."))
        if not self.vendor_id:
            raise UserError(_("Select a vendor before submitting."))
        if not self.line_ids:
            raise UserError(_("Add at least one item before submitting."))
        empty_lines = self.line_ids.filtered(
            lambda line: (
                not line.description
                or line.quantity <= 0
                or not line.unit
                or not line.source_attachment_ids
            )
        )
        if empty_lines:
            raise UserError(_("Each item needs a description, quantity, unit, and at least one photo."))

    def _ensure_ready_for_office_document(self, require_processing_state=False):
        self.ensure_one()
        if require_processing_state and self.state not in ("submitted", "mapped"):
            raise UserError(_("Submit the reference before creating office documents."))
        if self.state == "cancelled":
            raise UserError(_("Cancelled references cannot be processed."))
        if not self.vendor_id:
            raise UserError(_("Select a vendor before processing this reference."))
        if not self.line_ids:
            raise UserError(_("Add at least one item before processing this reference."))
        missing = self.line_ids.filtered(lambda line: not line.is_mapped)
        if missing:
            raise UserError(_("Map every line to a product, quantity, and unit before creating documents."))
        invalid_uom = self.line_ids.filtered(
            lambda line: not line.mapped_uom_id._has_common_reference(line.mapped_product_id.uom_id)
        )
        if invalid_uom:
            raise UserError(_("Mapped UoM must be in the same category as the product's default UoM."))
        non_stockable = self.line_ids.filtered(
            lambda line: line.mapped_product_id.type != "consu" or not line.mapped_product_id.is_storable
        )
        if non_stockable:
            raise UserError(_("Only stockable goods can be used for receipt creation."))

    def _check_office_processing_access(self):
        if self.env.su:
            return
        if not (
            self.env.user.has_group(OFFICE_GROUP)
            or self.env.user.has_group("stock.group_stock_manager")
        ):
            raise AccessError(_("Only office processing users can process manual inward references."))

    def _check_manager_access(self):
        if self.env.su:
            return
        if not self.env.user.has_group("stock.group_stock_manager"):
            raise AccessError(_("Only inventory managers can cancel manual inward references."))

    def _ensure_stock_reference(self):
        self.ensure_one()
        if not self.stock_reference_id:
            reference = self.env["stock.reference"].create({"name": self.name})
            self.with_context(cc_manual_inward_internal_write=True).stock_reference_id = reference.id
        return self.stock_reference_id

    def _incoming_picking_type(self):
        self.ensure_one()
        picking_type = self.warehouse_id.in_type_id
        if not picking_type:
            picking_type = self.env["purchase.order"]._get_picking_type(self.company_id.id)
        if not picking_type:
            raise UserError(_("Configure an incoming operation type for %(company)s.", company=self.company_id.display_name))
        return picking_type

    def _schedule_office_activity(self):
        office_group = self.env.ref(
            "cc_textile_tablet_inventory_transfer.group_manual_inward_office",
            raise_if_not_found=False,
        )
        users = self.env["res.users"]
        if office_group:
            users = users.sudo().search([
                ("active", "=", True),
                ("share", "=", False),
                ("all_group_ids", "in", office_group.id),
            ], limit=1)
        user = users[:1] or self.env.user
        for inward in self.filtered(lambda record: not record.activity_ids):
            inward.activity_schedule(
                activity_type_id=self.env.ref("mail.mail_activity_data_todo").id,
                summary=_("Process manual inward reference"),
                note=_("Map the tablet items, verify photos, then create the purchase order or receipt."),
                user_id=user.id,
            )

    @api.model
    def cc_textile_tablet_list_entries(self, query="", limit=20, offset=0):
        domain = Domain("source_is_tablet", "=", True)
        query = (query or "").strip()
        if query:
            domain &= Domain.OR([
                Domain("name", "ilike", query),
                Domain("vendor_id.name", "ilike", query),
            ])
        limit = int(limit)
        offset = int(offset)
        entries = self.search(domain, order="create_date desc", limit=limit + 1, offset=offset)
        has_more = len(entries) > limit
        return {
            "entries": [e._cc_textile_tablet_entry_summary() for e in entries[:limit]],
            "has_more": has_more,
        }

    def _create_revision(self, action_type, count_before, qty_before, count_after, qty_after, items_data=None, changes=None):
        self.ensure_one()
        self.env["cc.textile.manual.inward.revision"].create({
            "inward_id": self.id,
            "action_type": action_type,
            "count_before": count_before,
            "qty_before": qty_before,
            "count_after": count_after,
            "qty_after": qty_after,
            "items_json": json.dumps(items_data or []),
            "changes_json": json.dumps(changes or []),
        })

    def _cc_textile_tablet_entry_summary(self):
        self.ensure_one()
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state,
            "state_label": dict(self._fields["state"].selection).get(self.state, self.state),
            "vendor_name": self.vendor_id.display_name or "",
            "line_count": self.line_count,
            "total_quantity": self.total_quantity,
            "date": fields.Datetime.to_string(self.date),
            "can_add_lines": self.state in ("draft", "submitted"),
            "is_updated": self.is_updated,
            "revision_count": self.revision_count,
        }

    @api.model
    def cc_textile_tablet_get_entry(self, entry_id):
        entry = self.browse(int(entry_id)).exists()
        if not entry:
            raise UserError(_("Inward entry not found."))
        return entry._cc_textile_tablet_entry_payload()

    @api.model
    def cc_textile_tablet_add_lines_to_entry(self, entry_id, lines):
        entry = self.browse(int(entry_id)).exists()
        if not entry:
            raise UserError(_("Inward entry not found."))
        if entry.state not in ("draft", "submitted"):
            raise UserError(_("Cannot add items to a reference that is already being processed."))
        count_before = entry.line_count
        qty_before = entry.total_quantity
        added_items = []
        for line_values in lines or []:
            self._cc_textile_tablet_validate_line_values(line_values)
            line = self.env["cc.textile.manual.inward.line"].create({
                "inward_id": entry.id,
                "description": (line_values.get("description") or "").strip(),
                "quantity": float(line_values.get("quantity") or 0.0),
                "unit": line_values.get("unit") or "pcs",
                "unit_text": (line_values.get("unit_text") or "").strip(),
                "sub_qty": float(line_values.get("sub_qty") or 0.0),
                "sub_unit": (line_values.get("sub_unit") or "").strip(),
                "color_ids": [Command.set(_extract_attr_ids(line_values.get("color_ids")))],
                "size_ids": [Command.set(_extract_attr_ids(line_values.get("size_ids")))],
                "notes": (line_values.get("notes") or "").strip(),
                "combination_qtys_json": json.dumps(line_values.get("combination_qtys") or []),
            })
            line._create_attachments_from_tablet(line_values.get("photos") or [], "source_attachment_ids")
            added_items.append(line._cc_textile_tablet_revision_line_snapshot())
        entry._create_revision(
            action_type="lines_added",
            count_before=count_before,
            qty_before=qty_before,
            count_after=entry.line_count,
            qty_after=entry.total_quantity,
            items_data=added_items,
        )
        if entry.state == "draft":
            entry.action_submit()
        else:
            entry.message_post(
                body=_("%(count)s new item(s) added from tablet.", count=len(lines or [])),
                subtype_xmlid="mail.mt_note",
            )
        return entry._cc_textile_tablet_entry_payload()

    @api.model
    def cc_textile_tablet_update_line(self, line_id, vals):
        line = self.env["cc.textile.manual.inward.line"].browse(int(line_id)).exists()
        if not line:
            raise UserError(_("Line not found."))
        inward = line.inward_id
        if inward.state not in ("draft", "submitted"):
            raise UserError(_("Cannot update a line after the entry has been processed."))
        write_vals = {}
        if "description" in vals:
            desc = (vals["description"] or "").strip()
            if not desc:
                raise UserError(_("Description cannot be empty."))
            write_vals["description"] = desc
        if "quantity" in vals:
            qty = float(vals["quantity"] or 0.0)
            if qty <= 0:
                raise UserError(_("Quantity must be greater than zero."))
            write_vals["quantity"] = qty
        if "unit" in vals:
            write_vals["unit"] = vals["unit"] or "pcs"
        if "unit_text" in vals:
            write_vals["unit_text"] = (vals["unit_text"] or "").strip()
        if "sub_qty" in vals:
            write_vals["sub_qty"] = float(vals["sub_qty"] or 0.0)
        if "sub_unit" in vals:
            write_vals["sub_unit"] = (vals["sub_unit"] or "").strip()
        if "notes" in vals:
            write_vals["notes"] = (vals["notes"] or "").strip()
        if "color_ids" in vals:
            write_vals["color_ids"] = [Command.set(_extract_attr_ids(vals.get("color_ids")))]
        if "size_ids" in vals:
            write_vals["size_ids"] = [Command.set(_extract_attr_ids(vals.get("size_ids")))]
        if "combination_qtys" in vals:
            write_vals["combination_qtys_json"] = json.dumps(vals.get("combination_qtys") or [])
        if write_vals:
            line.write(write_vals)
        if vals.get("new_photos"):
            line._create_attachments_from_tablet(vals["new_photos"], "source_attachment_ids")
        return inward._cc_textile_tablet_entry_payload()

    @api.model
    def cc_textile_tablet_remove_line(self, line_id):
        line = self.env["cc.textile.manual.inward.line"].browse(int(line_id)).exists()
        if not line:
            raise UserError(_("Line not found."))
        inward = line.inward_id
        if inward.state not in ("draft", "submitted"):
            raise UserError(_("Cannot remove a line from a processed entry."))
        if inward.line_count <= 1:
            raise UserError(_("Cannot remove the last item. Cancel the entry instead."))
        line.unlink()
        return inward._cc_textile_tablet_entry_payload()

    @api.model
    def cc_textile_tablet_save_entry_edits(self, entry_id, note=None, lines=None):
        """Apply a full edit from the tablet wizard in one shot.

        ``lines`` is the desired final set of items; each may carry a
        ``server_id`` for an existing line. Existing lines are updated, lines
        without a server_id are created, and any existing line missing from the
        payload is removed. The vendor is never changed here. A single revision
        is logged for the whole edit so the history stays clean.
        """
        entry = self.browse(int(entry_id)).exists()
        if not entry:
            raise UserError(_("Inward entry not found."))
        if entry.state not in ("draft", "submitted"):
            raise UserError(_("Cannot edit a reference that is already being processed."))
        lines = lines or []
        if not lines:
            raise UserError(_("An inward entry needs at least one item."))

        count_before = entry.line_count
        qty_before = entry.total_quantity
        line_model = self.env["cc.textile.manual.inward.line"]
        existing = {line.id: line for line in entry.line_ids}
        kept_ids = set()
        added, modified, removed = [], [], []

        for line_values in lines:
            server_id = int(line_values.get("server_id") or 0)
            is_existing = bool(server_id and server_id in existing)
            self._cc_textile_tablet_validate_line_values(line_values, require_photo=not is_existing)
            write_vals = {
                "description": (line_values.get("description") or "").strip(),
                "quantity": float(line_values.get("quantity") or 0.0),
                "unit": line_values.get("unit") or "pcs",
                "unit_text": (line_values.get("unit_text") or "").strip(),
                "sub_qty": float(line_values.get("sub_qty") or 0.0),
                "sub_unit": (line_values.get("sub_unit") or "").strip(),
                "color_ids": [Command.set(_extract_attr_ids(line_values.get("color_ids")))],
                "size_ids": [Command.set(_extract_attr_ids(line_values.get("size_ids")))],
                "notes": (line_values.get("notes") or "").strip(),
                "combination_qtys_json": json.dumps(line_values.get("combination_qtys") or []),
            }
            if is_existing:
                line = existing[server_id]
                kept_ids.add(server_id)
                before_snap = line._cc_textile_tablet_revision_line_snapshot()
                line.write(write_vals)
                if line_values.get("photos"):
                    line._create_attachments_from_tablet(line_values.get("photos"), "source_attachment_ids")
                after_snap = line._cc_textile_tablet_revision_line_snapshot()
                if before_snap != after_snap or line_values.get("photos"):
                    modified.append(after_snap)
            else:
                write_vals["inward_id"] = entry.id
                line = line_model.create(write_vals)
                line._create_attachments_from_tablet(line_values.get("photos") or [], "source_attachment_ids")
                kept_ids.add(line.id)
                added.append(line._cc_textile_tablet_revision_line_snapshot())

        for line_id, line in existing.items():
            if line_id not in kept_ids:
                removed.append(line._cc_textile_tablet_revision_line_snapshot())
                line.unlink()

        if entry.line_count < 1:
            raise UserError(_("An inward entry needs at least one item."))

        if note is not None:
            entry.note = (note or "").strip()

        if added or modified or removed:
            if added and not modified and not removed:
                action_type, items_data = "lines_added", added
            elif removed and not added and not modified:
                action_type, items_data = "lines_removed", removed
            else:
                action_type, items_data = "line_modified", (modified + added + removed)
            entry._create_revision(
                action_type=action_type,
                count_before=count_before,
                qty_before=qty_before,
                count_after=entry.line_count,
                qty_after=entry.total_quantity,
                items_data=items_data,
            )
            entry.message_post(
                body=_("Inward entry edited from tablet."),
                subtype_xmlid="mail.mt_note",
            )
        return entry._cc_textile_tablet_entry_payload()

    @api.model
    def cc_textile_tablet_inward_bootstrap(self):
        warehouse = self._default_warehouse_id()
        color_attr = self.env["product.attribute"].sudo().search([("name", "ilike", "color")], limit=1)
        size_attr = self.env["product.attribute"].sudo().search([("name", "ilike", "size")], limit=1)
        color_values = self.env["product.attribute.value"].sudo().search(
            [("attribute_id", "=", color_attr.id)] if color_attr else [("id", "=", 0)],
            order="sequence, name",
        )
        size_values = self.env["product.attribute.value"].sudo().search(
            [("attribute_id", "=", size_attr.id)] if size_attr else [("id", "=", 0)],
            order="sequence, name",
        )
        return {
            "user": {
                "name": self.env.user.name,
                "company": self.env.company.display_name,
            },
            "warehouse": self._cc_textile_tablet_warehouse_payload(warehouse),
            "color_attribute_id": color_attr.id if color_attr else False,
            "size_attribute_id": size_attr.id if size_attr else False,
            "colors": [
                {"id": v.id, "name": v.name, "html_color": v.html_color or ""}
                for v in color_values
            ],
            "sizes": [
                {"id": v.id, "name": v.name}
                for v in size_values
            ],
        }

    @api.model
    def cc_textile_tablet_create_attribute_value(self, attribute_id, name):
        AttributeValue = self.env["product.attribute.value"].sudo()
        attr = self.env["product.attribute"].sudo().browse(int(attribute_id or 0)).exists()
        if not attr:
            raise UserError(_("Attribute not found."))
        name = (name or "").strip()
        if not name:
            raise UserError(_("Value name is required."))
        existing = AttributeValue.search(
            [("attribute_id", "=", attr.id), ("name", "=ilike", name)], limit=1
        )
        if existing:
            return {"id": existing.id, "name": existing.name, "html_color": existing.html_color or ""}
        value = AttributeValue.create({"attribute_id": attr.id, "name": name})
        return {"id": value.id, "name": value.name, "html_color": ""}

    @api.model
    def cc_textile_tablet_search_vendors(self, query="", limit=12):
        Partner = self.env["res.partner"]
        domain = Domain("active", "=", True) & Domain("supplier_rank", ">", 0)
        query = (query or "").strip()
        if query:
            search_domains = [
                Domain("name", "ilike", query),
                Domain("phone", "ilike", query),
                Domain("city", "ilike", query),
            ]
            if "mobile" in Partner._fields:
                search_domains.append(Domain("mobile", "ilike", query))
            domain &= Domain.OR(search_domains)
        vendors = Partner.search(domain, order="write_date desc, name", limit=limit)
        return [self._cc_textile_tablet_vendor_payload(vendor) for vendor in vendors]

    @api.model
    def cc_textile_tablet_create_vendor(self, values):
        values = values or {}
        name = (values.get("name") or "").strip()
        if not name:
            raise ValidationError(_("Vendor name is required."))
        phone = (values.get("phone") or "").strip()
        city = (values.get("city") or "").strip()
        if not phone and not city:
            raise ValidationError(_("Add a phone number or city so office can identify the vendor."))
        existing_vendor = self._cc_textile_tablet_find_existing_vendor(name, phone, city)
        if existing_vendor:
            return self._cc_textile_tablet_vendor_payload(existing_vendor)
        state_name = (values.get("state") or "").strip()
        state = self.env["res.country.state"]
        if state_name:
            state = state.search([("name", "ilike", state_name)], limit=1)
        partner_values = {
            "name": name,
            "company_type": "company",
            "supplier_rank": 1,
            "cc_manual_inward_tablet_vendor": True,
            "phone": phone,
            "city": city,
            "state_id": state.id,
        }
        if "mobile" in self.env["res.partner"]._fields:
            partner_values["mobile"] = (values.get("mobile") or "").strip()
        vendor = self.env["res.partner"].create(partner_values)
        return self._cc_textile_tablet_vendor_payload(vendor)

    @api.model
    def cc_textile_tablet_create_entry(self, values):
        values = values or {}
        tablet_token = (values.get("tablet_token") or "").strip()
        if tablet_token:
            existing_entry = self.search([("tablet_token", "=", tablet_token)], limit=1)
            if existing_entry:
                return existing_entry._cc_textile_tablet_entry_payload()
        vendor = self.env["res.partner"].browse(int(values.get("vendor_id") or 0)).exists()
        if not vendor or vendor.supplier_rank <= 0:
            raise UserError(_("Select a vendor before submitting."))
        warehouse = self.env["stock.warehouse"].browse(int(values.get("warehouse_id") or 0)).exists()
        if not warehouse:
            warehouse = self._default_warehouse_id()
        if not warehouse:
            raise UserError(_("Configure a warehouse before using tablet inventory transfer."))
        sale_order = self.env["sale.order"].browse(int(values.get("sale_order_id") or 0)).exists()
        inward_values = {
            "vendor_id": vendor.id,
            "warehouse_id": warehouse.id,
            "company_id": warehouse.company_id.id,
            "note": (values.get("note") or "").strip(),
            "source_is_tablet": True,
        }
        if sale_order:
            inward_values["sale_order_id"] = sale_order.id
        if tablet_token:
            inward_values["tablet_token"] = tablet_token
        inward = self.create(inward_values)
        for line_values in values.get("lines") or []:
            self._cc_textile_tablet_validate_line_values(line_values)
            line = self.env["cc.textile.manual.inward.line"].create({
                "inward_id": inward.id,
                "description": (line_values.get("description") or "").strip(),
                "quantity": float(line_values.get("quantity") or 0.0),
                "unit": line_values.get("unit") or "pcs",
                "unit_text": (line_values.get("unit_text") or "").strip(),
                "sub_qty": float(line_values.get("sub_qty") or 0.0),
                "sub_unit": (line_values.get("sub_unit") or "").strip(),
                "color_ids": [Command.set(_extract_attr_ids(line_values.get("color_ids")))],
                "size_ids": [Command.set(_extract_attr_ids(line_values.get("size_ids")))],
                "notes": (line_values.get("notes") or "").strip(),
                "combination_qtys_json": json.dumps(line_values.get("combination_qtys") or []),
            })
            line._create_attachments_from_tablet(line_values.get("photos") or [], "source_attachment_ids")
        inward.action_submit()
        return inward._cc_textile_tablet_entry_payload()

    @api.model
    def _cc_textile_tablet_validate_line_values(self, line_values, require_photo=True):
        line_values = line_values or {}
        if not (line_values.get("description") or "").strip():
            raise UserError(_("Each item needs a description."))
        if float(line_values.get("quantity") or 0.0) <= 0:
            raise UserError(_("Each item quantity must be greater than zero."))
        if not line_values.get("unit"):
            raise UserError(_("Each item needs a unit (Pcs, Set, Bundle or Others)."))
        if line_values.get("unit") == "other" and not (line_values.get("unit_text") or "").strip():
            raise UserError(_("Type the unit name when selecting Others (e.g. Roll, Box)."))
        # Existing lines keep their server-side photos, so a new photo is only
        # required when creating a brand-new line.
        if require_photo and not line_values.get("photos"):
            raise UserError(_("Each tablet item needs at least one photo."))

    @api.model
    def _cc_textile_tablet_find_existing_vendor(self, name, phone, city):
        Partner = self.env["res.partner"]
        if phone:
            vendor = Partner.search([
                ("supplier_rank", ">", 0),
                ("phone", "=", phone),
            ], limit=1)
            if vendor:
                return vendor
        domain = Domain("supplier_rank", ">", 0) & Domain("name", "=ilike", name)
        if city:
            domain &= Domain("city", "=ilike", city)
        return Partner.search(domain, limit=1)

    @api.model
    def _cc_textile_tablet_vendor_payload(self, vendor):
        mobile = vendor.mobile if "mobile" in vendor._fields else ""
        return {
            "id": vendor.id,
            "name": vendor.display_name,
            "phone": vendor.phone or mobile or "",
            "mobile": mobile or "",
            "city": vendor.city or "",
            "state": vendor.state_id.display_name if vendor.state_id else "",
        }

    @api.model
    def _cc_textile_tablet_warehouse_payload(self, warehouse):
        if not warehouse:
            return {}
        return {
            "id": warehouse.id,
            "name": warehouse.display_name,
            "company": warehouse.company_id.display_name,
        }

    def _cc_textile_tablet_entry_payload(self):
        self.ensure_one()
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state,
            "state_label": dict(self._fields["state"].selection).get(self.state, self.state),
            "vendor": self._cc_textile_tablet_vendor_payload(self.vendor_id),
            "warehouse": self._cc_textile_tablet_warehouse_payload(self.warehouse_id),
            "note": self.note or "",
            "line_count": self.line_count,
            "total_quantity": self.total_quantity,
            "source_photo_count": self.source_photo_count,
            "can_add_lines": self.state in ("draft", "submitted"),
            "is_updated": self.is_updated,
            "revision_count": self.revision_count,
            "revisions": [rev._cc_textile_tablet_revision_payload() for rev in self.revision_ids],
            "lines": [line._cc_textile_tablet_line_payload() for line in self.line_ids],
        }


class TextileManualInwardLine(models.Model):
    _name = "cc.textile.manual.inward.line"
    _description = "Manual Inward Reference Line"
    _order = "sequence, id"

    sequence = fields.Integer(default=10)
    inward_id = fields.Many2one(
        "cc.textile.manual.inward",
        required=True,
        ondelete="cascade",
        index=True,
    )
    company_id = fields.Many2one(related="inward_id.company_id", store=True, readonly=True)
    description = fields.Char(required=True)
    quantity = fields.Float(default=1.0, digits="Product Unit")
    notes = fields.Text()
    source_attachment_ids = fields.Many2many(
        "ir.attachment",
        "cc_textile_manual_inward_source_attachment_rel",
        "line_id",
        "attachment_id",
        string="Tablet Photos",
        copy=False,
    )
    verification_attachment_ids = fields.Many2many(
        "ir.attachment",
        "cc_textile_manual_inward_verification_attachment_rel",
        "line_id",
        "attachment_id",
        string="Office Photos",
        copy=False,
    )
    source_preview_attachment_id = fields.Many2one(
        "ir.attachment",
        compute="_compute_photo_counts",
        string="Tablet Photo",
    )
    verification_preview_attachment_id = fields.Many2one(
        "ir.attachment",
        compute="_compute_photo_counts",
        string="Office Photo",
    )
    source_photo_count = fields.Integer(compute="_compute_photo_counts")
    verification_photo_count = fields.Integer(compute="_compute_photo_counts")
    unit_text = fields.Char(string="Unit Name")  # custom unit name when unit == "other"
    unit = fields.Selection(
        [("pcs", "Pcs"), ("set", "Set"), ("bundle", "Bundle"), ("other", "Others")],
        string="Unit",
        default="pcs",
        required=True,
    )
    sub_qty = fields.Float(string="Inner Quantity", digits="Product Unit")
    sub_unit = fields.Char(string="Inner Unit")
    color_ids = fields.Many2many(
        "product.attribute.value",
        "cc_textile_inward_line_color_rel",
        "line_id",
        "value_id",
        string="Colors",
        domain="[('attribute_id.name', 'ilike', 'color')]",
    )
    size_ids = fields.Many2many(
        "product.attribute.value",
        "cc_textile_inward_line_size_rel",
        "line_id",
        "value_id",
        string="Sizes",
        domain="[('attribute_id.name', 'ilike', 'size')]",
    )
    combination_qtys_json = fields.Text(string="Combination Quantities")
    combination_summary = fields.Html(
        string="Combination Qtys",
        compute="_compute_combination_summary",
        sanitize=False,
    )
    mapped_product_id = fields.Many2one(
        "product.product",
        string="Mapped Product",
        domain=[("type", "=", "consu"), ("is_storable", "=", True)],
        check_company=True,
    )
    mapped_quantity = fields.Float(string="Mapped Quantity", digits="Product Unit")
    mapped_uom_id = fields.Many2one("uom.uom", string="Mapped Unit")
    is_mapped = fields.Boolean(compute="_compute_is_mapped", store=True)
    purchase_line_id = fields.Many2one("purchase.order.line", readonly=True, copy=False)
    stock_move_id = fields.Many2one("stock.move", readonly=True, copy=False)

    _TRACKED_FIELDS = {"description", "quantity", "unit", "unit_text", "sub_qty", "sub_unit"}

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_office_field_write_access(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._check_office_field_write_access(vals)
        tracking = self._TRACKED_FIELDS & set(vals)
        has_color_change = "color_ids" in vals
        has_size_change = "size_ids" in vals
        if tracking or has_color_change or has_size_change:
            old_snapshots = {line.id: line._cc_textile_tablet_revision_line_snapshot() for line in self}
        result = super().write(vals)
        if tracking or has_color_change or has_size_change:
            for line in self:
                old = old_snapshots.get(line.id, {})
                new = line._cc_textile_tablet_revision_line_snapshot()
                changes = line._compute_line_changes(old, new)
                if changes:
                    line.inward_id._create_revision(
                        action_type="line_modified",
                        count_before=line.inward_id.line_count,
                        qty_before=old.get("quantity", line.quantity),
                        count_after=line.inward_id.line_count,
                        qty_after=line.inward_id.total_quantity,
                        changes=changes,
                        items_data=[old],
                    )
        return result

    def unlink(self):
        snapshots_by_inward = {}
        for line in self:
            snapshots_by_inward.setdefault(line.inward_id, []).append(
                line._cc_textile_tablet_revision_line_snapshot()
            )
        result = super().unlink()
        for inward, snapshots in snapshots_by_inward.items():
            if inward.exists():
                inward._create_revision(
                    action_type="lines_removed",
                    count_before=inward.line_count + len(snapshots),
                    qty_before=inward.total_quantity + sum(s.get("quantity", 0) for s in snapshots),
                    count_after=inward.line_count,
                    qty_after=inward.total_quantity,
                    items_data=snapshots,
                )
        return result

    def _check_office_field_write_access(self, vals):
        if self.env.su or not (OFFICE_LINE_FIELDS & set(vals)):
            return
        if not (
            self.env.user.has_group(OFFICE_GROUP)
            or self.env.user.has_group("stock.group_stock_manager")
        ):
            raise AccessError(_("Only office processing users can update product mapping and verification fields."))

    @api.depends("source_attachment_ids", "verification_attachment_ids")
    def _compute_photo_counts(self):
        for line in self:
            line.source_photo_count = len(line.source_attachment_ids)
            line.verification_photo_count = len(line.verification_attachment_ids)
            line.source_preview_attachment_id = line.source_attachment_ids[:1]
            line.verification_preview_attachment_id = line.verification_attachment_ids[:1]

    @api.depends("mapped_product_id", "mapped_quantity", "mapped_uom_id")
    def _compute_is_mapped(self):
        for line in self:
            line.is_mapped = bool(line.mapped_product_id and line.mapped_quantity > 0 and line.mapped_uom_id)

    @api.depends("combination_qtys_json")
    def _compute_combination_summary(self):
        _badge = (
            'background:#f0ebff;color:#6b3bb5;font-weight:500;'
            'border-radius:3px;padding:1px 7px;font-size:11px;white-space:nowrap;'
        )
        for line in self:
            try:
                combos = json.loads(line.combination_qtys_json or "[]")
            except (json.JSONDecodeError, TypeError):
                combos = []
            if not combos:
                line.combination_summary = False
                continue
            rows = []
            for i in range(0, len(combos), 2):
                pair = combos[i:i + 2]
                cells = "".join(
                    '<td style="padding:1px 5px 1px 0;">'
                    f'<span style="{_badge}">'
                    f'{"/".join(filter(None, [c.get("color_name"), c.get("size_name")]))}'
                    f'<strong style="margin-left:3px;">×{c.get("qty", 0)}</strong>'
                    '</span></td>'
                    for c in pair
                )
                rows.append(f"<tr>{cells}</tr>")
            line.combination_summary = (
                '<table style="border-collapse:collapse;line-height:1.8;">'
                + "".join(rows)
                + "</table>"
            )

    @api.onchange("mapped_product_id")
    def _onchange_mapped_product_id(self):
        for line in self:
            if line.mapped_product_id and not line.mapped_uom_id:
                line.mapped_uom_id = line.mapped_product_id.uom_id
            if line.mapped_product_id and not line.mapped_quantity:
                line.mapped_quantity = line.quantity

    @api.constrains("quantity", "mapped_quantity")
    def _check_quantities(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_("Manual quantity must be greater than zero."))
            if line.mapped_quantity and line.mapped_quantity <= 0:
                raise ValidationError(_("Mapped quantity must be greater than zero."))

    def _prepare_direct_receipt_move_values(self, picking_type, vendor_location, location_dest, stock_reference):
        self.ensure_one()
        return {
            "description_picking": self.description,
            "product_id": self.mapped_product_id.id,
            "product_uom_qty": self.mapped_quantity,
            "product_uom": self.mapped_uom_id.id,
            "location_id": vendor_location.id,
            "location_dest_id": location_dest.id,
            "company_id": self.company_id.id,
            "picking_type_id": picking_type.id,
            "warehouse_id": picking_type.warehouse_id.id,
            "origin": self.inward_id.name,
            "partner_id": self.inward_id.vendor_id.id,
            "reference_ids": [Command.link(stock_reference.id)],
            "cc_manual_inward_line_id": self.id,
        }

    def _create_attachments_from_tablet(self, photos, field_name):
        self.ensure_one()
        attachments = self.env["ir.attachment"]
        for photo in photos:
            data = photo.get("data")
            if not data:
                continue
            try:
                base64.b64decode(data, validate=True)
            except Exception as exc:
                raise UserError(_("One uploaded photo is not valid.")) from exc
            mimetype = photo.get("type") or "image/jpeg"
            if not mimetype.startswith("image/"):
                raise UserError(_("Only image uploads are allowed for item photos."))
            attachments |= self.env["ir.attachment"].create({
                "name": photo.get("name") or _("Item photo"),
                "datas": data,
                "mimetype": mimetype,
                "res_model": self._name,
                "res_id": self.id,
            })
        if attachments:
            self.write({field_name: [Command.link(attachment.id) for attachment in attachments]})
        return attachments

    def _cc_textile_unit_label(self):
        self.ensure_one()
        if self.unit == "other" and (self.unit_text or "").strip():
            return self.unit_text.strip()
        return dict(self._fields["unit"].selection).get(self.unit, self.unit or "pcs")

    def _cc_textile_tablet_line_payload(self):
        self.ensure_one()
        return {
            "id": self.id,
            "description": self.description,
            "quantity": self.quantity,
            "unit": self.unit or "pcs",
            "unit_text": self.unit_text or "",
            "unit_label": self._cc_textile_unit_label(),
            "sub_qty": self.sub_qty or 0.0,
            "sub_unit": self.sub_unit or "",
            "color_ids": [
                {"id": v.id, "name": v.name, "html_color": v.html_color or ""}
                for v in self.color_ids
            ],
            "size_ids": [
                {"id": v.id, "name": v.name}
                for v in self.size_ids
            ],
            "notes": self.notes or "",
            "combination_qtys": json.loads(self.combination_qtys_json or "[]"),
            "photo_count": self.source_photo_count,
            "photo_urls": [
                f"/web/image/ir.attachment/{attachment.id}/raw"
                for attachment in self.source_attachment_ids
            ],
        }

    def _cc_textile_tablet_revision_line_snapshot(self):
        self.ensure_one()
        return {
            "description": self.description or "",
            "quantity": self.quantity,
            "unit": self._cc_textile_unit_label(),
            "sub_qty": self.sub_qty or 0.0,
            "sub_unit": self.sub_unit or "",
            "colors": [v.name for v in self.color_ids],
            "sizes": [v.name for v in self.size_ids],
            "notes": self.notes or "",
            "combination_count": len(json.loads(self.combination_qtys_json or "[]")),
        }

    def _compute_line_changes(self, old, new):
        label_map = {
            "description": _("Description"),
            "quantity": _("Quantity"),
            "unit": _("Unit"),
            "sub_qty": _("Inner Qty"),
            "sub_unit": _("Inner Unit"),
            "colors": _("Colors"),
            "sizes": _("Sizes"),
            "notes": _("Notes"),
        }
        changes = []
        for field, label in label_map.items():
            old_val = old.get(field)
            new_val = new.get(field)
            if isinstance(old_val, list):
                old_val = ", ".join(old_val) if old_val else ""
                new_val = ", ".join(new_val) if new_val else ""
            if str(old_val) != str(new_val):
                changes.append({"field": field, "label": str(label), "old": str(old_val or ""), "new": str(new_val or "")})
        return changes


class TextileManualInwardRevision(models.Model):
    _name = "cc.textile.manual.inward.revision"
    _description = "Manual Inward Revision"
    _order = "date desc, id desc"

    inward_id = fields.Many2one(
        "cc.textile.manual.inward",
        required=True,
        ondelete="cascade",
        index=True,
        readonly=True,
    )
    date = fields.Datetime(default=fields.Datetime.now, readonly=True)
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user, readonly=True)
    action_type = fields.Selection(
        [
            ("lines_added", "Items Added"),
            ("line_modified", "Item Modified"),
            ("lines_removed", "Items Removed"),
        ],
        required=True,
        readonly=True,
    )
    count_before = fields.Integer(readonly=True)
    qty_before = fields.Float(digits="Product Unit", readonly=True)
    count_after = fields.Integer(readonly=True)
    qty_after = fields.Float(digits="Product Unit", readonly=True)
    items_json = fields.Text(readonly=True)
    changes_json = fields.Text(readonly=True)

    def _cc_textile_tablet_revision_payload(self):
        self.ensure_one()
        items = []
        changes = []
        try:
            items = json.loads(self.items_json or "[]")
        except (json.JSONDecodeError, TypeError):
            pass
        try:
            changes = json.loads(self.changes_json or "[]")
        except (json.JSONDecodeError, TypeError):
            pass
        return {
            "id": self.id,
            "date": fields.Datetime.to_string(self.date),
            "user_name": self.user_id.name or "",
            "action_type": self.action_type,
            "action_label": dict(self._fields["action_type"].selection).get(self.action_type, self.action_type),
            "count_before": self.count_before,
            "qty_before": self.qty_before,
            "count_after": self.count_after,
            "qty_after": self.qty_after,
            "items": items,
            "changes": changes,
        }


class StockMove(models.Model):
    _inherit = "stock.move"

    cc_manual_inward_line_id = fields.Many2one(
        "cc.textile.manual.inward.line",
        string="Manual Inward Line",
        copy=False,
        readonly=True,
    )
