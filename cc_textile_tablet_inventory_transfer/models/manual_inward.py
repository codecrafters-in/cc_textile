import base64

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
    line_count = fields.Integer(compute="_compute_counts")
    source_photo_count = fields.Integer(compute="_compute_counts")
    verification_photo_count = fields.Integer(compute="_compute_counts")
    receipt_count = fields.Integer(compute="_compute_counts")
    purchase_order_count = fields.Integer(compute="_compute_counts")
    mapped_line_count = fields.Integer(compute="_compute_counts")
    total_quantity = fields.Float(compute="_compute_counts", digits="Product Unit")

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
        sequence = self.env["ir.sequence"].sudo()
        for vals in vals_list:
            if vals.get("name", _("New")) == _("New"):
                vals["name"] = sequence.next_by_code("cc.textile.manual.inward") or _("New")
            if vals.get("warehouse_id") and not vals.get("company_id"):
                vals["company_id"] = self.env["stock.warehouse"].browse(vals["warehouse_id"]).company_id.id
        return super().create(vals_list)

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
                or not line.unit_text
                or not line.source_attachment_ids
            )
        )
        if empty_lines:
            raise UserError(_("Each item needs a description, quantity, unit seen, and at least one photo."))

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
    def cc_textile_tablet_inward_bootstrap(self):
        warehouse = self._default_warehouse_id()
        return {
            "user": {
                "name": self.env.user.name,
                "company": self.env.company.display_name,
            },
            "warehouse": self._cc_textile_tablet_warehouse_payload(warehouse),
        }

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
        inward_values = {
            "vendor_id": vendor.id,
            "warehouse_id": warehouse.id,
            "company_id": warehouse.company_id.id,
            "note": (values.get("note") or "").strip(),
            "source_is_tablet": True,
        }
        if tablet_token:
            inward_values["tablet_token"] = tablet_token
        inward = self.create(inward_values)
        for line_values in values.get("lines") or []:
            self._cc_textile_tablet_validate_line_values(line_values)
            line = self.env["cc.textile.manual.inward.line"].create({
                "inward_id": inward.id,
                "description": (line_values.get("description") or "").strip(),
                "quantity": float(line_values.get("quantity") or 0.0),
                "unit_text": (line_values.get("unit_text") or "").strip(),
                "notes": (line_values.get("notes") or "").strip(),
            })
            line._create_attachments_from_tablet(line_values.get("photos") or [], "source_attachment_ids")
        inward.action_submit()
        return inward._cc_textile_tablet_entry_payload()

    @api.model
    def _cc_textile_tablet_validate_line_values(self, line_values):
        line_values = line_values or {}
        if not (line_values.get("description") or "").strip():
            raise UserError(_("Each item needs a description."))
        if float(line_values.get("quantity") or 0.0) <= 0:
            raise UserError(_("Each item quantity must be greater than zero."))
        if not (line_values.get("unit_text") or "").strip():
            raise UserError(_("Each item needs the unit seen at the warehouse."))
        if not line_values.get("photos"):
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
            "line_count": self.line_count,
            "total_quantity": self.total_quantity,
            "source_photo_count": self.source_photo_count,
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
    unit_text = fields.Char(string="Unit Seen")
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

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_office_field_write_access(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._check_office_field_write_access(vals)
        return super().write(vals)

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

    def _cc_textile_tablet_line_payload(self):
        self.ensure_one()
        return {
            "id": self.id,
            "description": self.description,
            "quantity": self.quantity,
            "unit_text": self.unit_text or "",
            "notes": self.notes or "",
            "photo_count": self.source_photo_count,
            "photo_urls": [
                f"/web/image/ir.attachment/{attachment.id}/raw"
                for attachment in self.source_attachment_ids
            ],
        }


class StockMove(models.Model):
    _inherit = "stock.move"

    cc_manual_inward_line_id = fields.Many2one(
        "cc.textile.manual.inward.line",
        string="Manual Inward Line",
        copy=False,
        readonly=True,
    )
