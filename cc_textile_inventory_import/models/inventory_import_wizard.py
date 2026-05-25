import base64
import csv
import io

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class TextileInventoryImportWizard(models.TransientModel):
    _name = "cc.textile.inventory.import.wizard"
    _description = "Textile Inventory Import Wizard"

    upload_file = fields.Binary(string="CSV File")
    filename = fields.Char()
    sample_file = fields.Binary(
        string="Sample CSV",
        readonly=True,
        default=lambda self: self._default_sample_file(),
    )
    sample_filename = fields.Char(default="textile_inventory_import_sample.csv")
    location_id = fields.Many2one(
        "stock.location",
        string="Stock Location",
        required=True,
        domain=[("usage", "=", "internal")],
        default=lambda self: self._default_location_id(),
    )
    archive_missing_variants = fields.Boolean(
        string="Archive Variants Missing From File",
        default=True,
        help="Archive generated variant combinations that are not present in the CSV.",
    )
    create_missing_taxes = fields.Boolean(
        string="Create Missing Taxes",
        default=True,
        help="Create simple percentage sales/purchase taxes when the CSV tax rate is not found.",
    )
    product_name_column = fields.Char(string="Product Name Column")
    reference_column = fields.Char(string="Design / Reference Column")
    category_column = fields.Char(string="Category Column")
    uom_column = fields.Char(string="UoM Column")
    hsn_column = fields.Char(string="HSN Column")
    barcode_column = fields.Char(string="Barcode Column")
    quantity_column = fields.Char(string="On Hand Quantity Column")
    sale_price_column = fields.Char(string="Sales Price Column")
    sale_price_fallback_column = fields.Char(string="MRP / Sales Price Fallback Column")
    cost_column = fields.Char(string="Cost Column")
    cost_fallback_column = fields.Char(string="Purchase Price / Cost Fallback Column")
    sale_tax_column = fields.Char(string="Sales Tax % Column")
    purchase_tax_column = fields.Char(string="Purchase Tax % Column")
    attribute_1_name = fields.Char(string="Attribute 1 Name", default="Size")
    attribute_1_column = fields.Char(string="Attribute 1 Value Column")
    attribute_2_name = fields.Char(string="Attribute 2 Name", default="Color")
    attribute_2_column = fields.Char(string="Attribute 2 Value Column")
    preview = fields.Text(readonly=True)
    sample_structure = fields.Text(
        string="Sample Structure",
        readonly=True,
        default=lambda self: self._default_sample_structure(),
    )
    result_summary = fields.Text(readonly=True)

    COLUMN_ALIASES = {
        "product_name_column": ("ItemName", "Product Name", "Product", "Name"),
        "reference_column": ("DesignNo", "Internal Reference", "Reference", "SKU", "Design No"),
        "category_column": ("ItemCategoryName", "Category", "Product Category"),
        "uom_column": ("UOM", "UoM", "Unit of Measure"),
        "hsn_column": ("HSNCode", "HSN", "HSN Code"),
        "barcode_column": ("BarCode", "Barcode", "EAN", "UPC"),
        "quantity_column": ("CurrentStock", "On Hand", "Quantity", "Qty", "Stock"),
        "sale_price_column": ("SellRate", "Sales Price", "Sale Price", "Price"),
        "sale_price_fallback_column": ("MRP", "List Price", "MRP Price"),
        "cost_column": ("CostPrice", "Cost", "Cost Price"),
        "cost_fallback_column": ("PurchasePrice", "Purchase Price"),
        "sale_tax_column": ("GSTPercentageForSales", "Sales Tax", "Sales Tax %"),
        "purchase_tax_column": ("GSTPercentageForPurchase", "Purchase Tax", "Purchase Tax %"),
        "attribute_1_column": ("SizeName", "Size"),
        "attribute_2_column": ("ColorName", "Color", "Colour"),
    }
    REQUIRED_MAPPING_FIELDS = (
        "product_name_column",
        "reference_column",
        "barcode_column",
        "quantity_column",
    )

    def _default_location_id(self):
        warehouse = self.env["stock.warehouse"].search(
            [("company_id", "=", self.env.company.id)], limit=1
        )
        if warehouse:
            return warehouse.lot_stock_id
        return self.env["stock.location"].search(
            [("usage", "=", "internal"), ("company_id", "in", [False, self.env.company.id])],
            limit=1,
        )

    @api.onchange("upload_file")
    def _onchange_upload_file(self):
        self._auto_map_columns()

    def action_preview(self):
        self.ensure_one()
        self._auto_map_columns()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_download_sample_csv(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "target": "self",
            "url": (
                "/web/content?model=%s&id=%s&field=sample_file&"
                "filename_field=sample_filename&download=true"
            )
            % (self._name, self.id),
        }

    def action_import(self):
        self.ensure_one()
        raw_rows, fieldnames = self._read_csv_rows()
        self._auto_map_columns(fieldnames, raw_rows)
        rows = self._map_rows(raw_rows, fieldnames)
        self._validate_rows(rows)

        rows_by_template = {}
        for row in rows:
            template_key = (self._clean(row["product_name"]), self._clean(row["reference"]))
            rows_by_template.setdefault(template_key, []).append(row)

        stats = {
            "templates_created": 0,
            "templates_updated": 0,
            "variants_updated": 0,
            "variants_archived": 0,
            "stock_lines": 0,
        }
        warnings = []

        attribute_mappings = self._attribute_mappings()
        imported_templates = self.env["product.template"]

        for (_item_name, _design_no), template_rows in rows_by_template.items():
            template, created = self._get_or_create_template(template_rows[0], warnings)
            imported_templates |= template
            stats["templates_created" if created else "templates_updated"] += 1

            expected_keys = self._update_template_attributes(
                template, template_rows, attribute_mappings
            )
            template._create_variant_ids()

            row_variant_ids = self._update_variants(template, template_rows, stats, warnings)
            if self.archive_missing_variants:
                stats["variants_archived"] += self._archive_extra_variants(
                    template, expected_keys, row_variant_ids
                )

        self.result_summary = self._build_summary(stats, warnings)
        product_action = self._action_open_imported_templates(imported_templates)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "sticky": False,
                "message": self.result_summary,
                "next": product_action,
            },
        }

    def _read_csv_rows(self):
        if not self.upload_file:
            raise UserError(_("Please upload a CSV file."))
        try:
            decoded = base64.b64decode(self.upload_file).decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise UserError(_("The uploaded file must be a UTF-8 CSV file.")) from exc

        reader = csv.DictReader(io.StringIO(decoded))
        if not reader.fieldnames:
            raise UserError(_("The uploaded CSV file has no header row."))
        rows = [row for row in reader if any(self._clean(value) for value in row.values())]
        if not rows:
            raise UserError(_("The uploaded CSV file has no data rows."))
        return rows, reader.fieldnames

    def _auto_map_columns(self, fieldnames=None, rows=None):
        if not self.upload_file and fieldnames is None:
            return
        if fieldnames is None or rows is None:
            try:
                rows, fieldnames = self._read_csv_rows()
            except UserError as exc:
                self.preview = str(exc)
                return

        for field_name, aliases in self.COLUMN_ALIASES.items():
            if not self[field_name]:
                match = self._match_column(fieldnames, aliases)
                if match:
                    self[field_name] = match

        self.preview = self._build_preview(fieldnames, rows)

    def _map_rows(self, raw_rows, fieldnames):
        self._validate_mapping(fieldnames)
        mapped_rows = []
        for row in raw_rows:
            mapped_rows.append(
                {
                    "product_name": self._mapped_value(row, self.product_name_column),
                    "reference": self._mapped_value(row, self.reference_column),
                    "category": self._mapped_value(row, self.category_column),
                    "uom": self._mapped_value(row, self.uom_column),
                    "hsn_code": self._mapped_value(row, self.hsn_column),
                    "barcode": self._mapped_value(row, self.barcode_column),
                    "quantity": self._mapped_value(row, self.quantity_column),
                    "sale_price": self._mapped_value(row, self.sale_price_column),
                    "sale_price_fallback": self._mapped_value(
                        row, self.sale_price_fallback_column
                    ),
                    "cost": self._mapped_value(row, self.cost_column),
                    "cost_fallback": self._mapped_value(row, self.cost_fallback_column),
                    "sale_tax": self._mapped_value(row, self.sale_tax_column),
                    "purchase_tax": self._mapped_value(row, self.purchase_tax_column),
                    "attributes": {
                        attribute_name: self._mapped_value(row, column)
                        for attribute_name, column, _display_type in self._attribute_mappings()
                    },
                }
            )
        return mapped_rows

    def _validate_mapping(self, fieldnames):
        errors = []
        for field_name in self.REQUIRED_MAPPING_FIELDS:
            if not self[field_name]:
                errors.append(_("%s is required.") % self._fields[field_name].string)

        if not self._attribute_mappings():
            errors.append(_("At least one attribute name and value column is required."))

        mapped_columns = [
            self.product_name_column,
            self.reference_column,
            self.category_column,
            self.uom_column,
            self.hsn_column,
            self.barcode_column,
            self.quantity_column,
            self.sale_price_column,
            self.sale_price_fallback_column,
            self.cost_column,
            self.cost_fallback_column,
            self.sale_tax_column,
            self.purchase_tax_column,
            self.attribute_1_column,
            self.attribute_2_column,
        ]
        for column in filter(None, mapped_columns):
            if column not in fieldnames:
                errors.append(_("Mapped column %(column)s does not exist in the CSV.") % {"column": column})

        if errors:
            raise UserError("\n".join(errors))

    def _attribute_mappings(self):
        mappings = []
        if self._clean(self.attribute_1_name) and self._clean(self.attribute_1_column):
            mappings.append((self._clean(self.attribute_1_name), self._clean(self.attribute_1_column), "pills"))
        if self._clean(self.attribute_2_name) and self._clean(self.attribute_2_column):
            mappings.append((self._clean(self.attribute_2_name), self._clean(self.attribute_2_column), "color"))
        return mappings

    def _validate_rows(self, rows):
        sku_keys = {}
        barcodes = {}
        errors = []
        for index, row in enumerate(rows, start=2):
            item_name = self._clean(row.get("product_name"))
            design_no = self._clean(row.get("reference"))
            attribute_values = tuple(self._clean(value) for value in row.get("attributes", {}).values())
            barcode = self._clean(row.get("barcode"))
            if not item_name or not design_no:
                errors.append(
                    _("Row %(row)s: product name and design/reference are required.")
                    % {"row": index}
                )
            if not any(attribute_values):
                errors.append(
                    _("Row %(row)s: at least one mapped attribute value is required.")
                    % {"row": index}
                )
            if not barcode:
                errors.append(_("Row %(row)s: barcode is required.") % {"row": index})

            sku_key = (item_name, design_no) + attribute_values
            if sku_key in sku_keys:
                errors.append(
                    _("Rows %(first)s and %(second)s define the same variant: %(variant)s.")
                    % {"first": sku_keys[sku_key], "second": index, "variant": sku_key}
                )
            sku_keys[sku_key] = index

            if barcode:
                if barcode in barcodes:
                    errors.append(
                        _("Rows %(first)s and %(second)s reuse barcode %(barcode)s.")
                        % {"first": barcodes[barcode], "second": index, "barcode": barcode}
                )
                barcodes[barcode] = index

        if errors:
            raise UserError("\n".join(errors[:20]))

    def _get_or_create_template(self, row, warnings):
        ProductTemplate = self.env["product.template"]
        item_name = self._clean(row["product_name"])
        design_no = self._clean(row["reference"])
        product_name = "%s %s" % (item_name, design_no)

        template = ProductTemplate.search([("default_code", "=", design_no)], limit=1)
        if not template:
            template = ProductTemplate.search([("name", "=", product_name)], limit=1)

        values = {
            "name": product_name,
            "default_code": design_no,
            "type": "consu",
            "sale_ok": True,
            "purchase_ok": True,
            "allow_out_of_stock_order": False,
            "categ_id": self._get_or_create_category(row).id,
            "uom_id": self._get_uom(row).id,
            "list_price": self._row_sale_price(row),
            "standard_price": self._row_cost(row),
        }
        if "uom_po_id" in ProductTemplate._fields:
            values["uom_po_id"] = self._get_uom(row).id
        if "is_storable" in ProductTemplate._fields:
            values["is_storable"] = True
        if "l10n_in_hsn_code" in ProductTemplate._fields:
            values["l10n_in_hsn_code"] = self._clean(row.get("hsn_code"))

        sale_tax = self._find_tax(row.get("sale_tax"), "sale", warnings)
        purchase_tax = self._find_tax(row.get("purchase_tax"), "purchase", warnings)
        if sale_tax:
            values["taxes_id"] = [(6, 0, sale_tax.ids)]
        if purchase_tax:
            values["supplier_taxes_id"] = [(6, 0, purchase_tax.ids)]

        if template:
            template.write(values)
            return template, False
        return ProductTemplate.with_context(skip_cc_textile_auto_barcode=True).create(values), True

    def _update_template_attributes(self, template, rows, attribute_mappings):
        expected_keys = set()
        values_by_attribute = {}

        for row in rows:
            attributes = row.get("attributes", {})
            expected_keys.add(self._row_variant_key(row))
            for attribute_name, _column, display_type in attribute_mappings:
                value_name = self._clean(attributes.get(attribute_name))
                if not value_name:
                    continue
                attribute = self._get_or_create_attribute(attribute_name, display_type)
                values_by_attribute.setdefault(
                    attribute.id, [attribute, self.env["product.attribute.value"]]
                )
                values_by_attribute[attribute.id][1] |= self._get_or_create_attribute_value(
                    attribute, value_name
                )

        for attribute, values in values_by_attribute.values():
            self._set_attribute_line(template, attribute, values)
        return expected_keys

    def _update_variants(self, template, rows, stats, warnings):
        row_variant_ids = set()
        for row in rows:
            variant = self._find_variant(template, self._row_variant_key(row))
            if not variant:
                raise UserError(
                    _("Could not find generated variant for %(product)s / %(variant)s.")
                    % {
                        "product": template.display_name,
                        "variant": ", ".join(self._row_variant_key(row)),
                    }
                )

            barcode = self._clean(row.get("barcode"))
            barcode_product = self.env["product.product"].search([("barcode", "=", barcode)], limit=1)
            if barcode_product and barcode_product != variant:
                raise UserError(
                    _("Barcode %(barcode)s is already assigned to %(product)s.")
                    % {"barcode": barcode, "product": barcode_product.display_name}
                )

            values = {
                "active": True,
                "default_code": self._clean(row.get("reference")),
                "barcode": barcode,
                "standard_price": self._row_cost(row),
            }
            variant.write(values)
            row_variant_ids.add(variant.id)
            stats["variants_updated"] += 1
            self._apply_inventory_quantity(variant, row)
            stats["stock_lines"] += 1

            if self._row_sale_price(row) != template.list_price:
                warnings.append(
                    _(
                        "Variant %(variant)s has a different row sale price than its template; "
                        "standard Odoo keeps the sale price on the product template."
                    )
                    % {"variant": variant.display_name}
                )

        return row_variant_ids

    def _archive_extra_variants(self, template, expected_keys, row_variant_ids):
        archived = 0
        for variant in template.with_context(active_test=False).product_variant_ids:
            if variant.id in row_variant_ids or not variant.active:
                continue
            if self._variant_key(variant) not in expected_keys:
                variant.active = False
                archived += 1
        return archived

    def _apply_inventory_quantity(self, variant, row):
        quantity = self._float(row.get("quantity"))
        self.env["stock.quant"].with_context(inventory_mode=True).create(
            {
                "product_id": variant.id,
                "location_id": self.location_id.id,
                "inventory_quantity_auto_apply": quantity,
            }
        )

    def _set_attribute_line(self, template, attribute, values):
        line = template.attribute_line_ids.filtered(lambda l: l.attribute_id == attribute)[:1]
        if line:
            line.write({"value_ids": [(6, 0, values.ids)]})
        else:
            self.env["product.template.attribute.line"].create(
                {
                    "product_tmpl_id": template.id,
                    "attribute_id": attribute.id,
                    "value_ids": [(6, 0, values.ids)],
                }
            )

    def _find_variant(self, template, row_key):
        variants = template.with_context(active_test=False).product_variant_ids
        for variant in variants:
            if self._variant_key(variant) == row_key:
                return variant
        return self.env["product.product"]

    def _variant_key(self, variant):
        values_by_attribute = {}
        for value in variant.product_template_attribute_value_ids:
            values_by_attribute[value.attribute_id.name] = value.name
        return tuple(
            self._clean(values_by_attribute.get(attribute_name))
            for attribute_name, _column, _display_type in self._attribute_mappings()
        )

    def _row_variant_key(self, row):
        attributes = row.get("attributes", {})
        return tuple(
            self._clean(attributes.get(attribute_name))
            for attribute_name, _column, _display_type in self._attribute_mappings()
        )

    def _get_or_create_attribute(self, name, display_type):
        Attribute = self.env["product.attribute"]
        attribute = Attribute.search([("name", "=", name)], limit=1)
        if attribute:
            return attribute
        return Attribute.create(
            {
                "name": name,
                "display_type": display_type,
                "create_variant": "always",
            }
        )

    def _get_or_create_attribute_value(self, attribute, name):
        Value = self.env["product.attribute.value"]
        value = Value.search([("attribute_id", "=", attribute.id), ("name", "=", name)], limit=1)
        if value:
            return value
        return Value.create({"attribute_id": attribute.id, "name": name})

    def _get_or_create_category(self, row):
        category_name = self._clean(row.get("category")) or self._clean(row.get("product_name"))
        ProductCategory = self.env["product.category"]
        category = ProductCategory.search([("name", "=", category_name)], limit=1)
        if category:
            return category
        return ProductCategory.create({"name": category_name})

    def _get_uom(self, row):
        uom_name = self._clean(row.get("uom"))
        if uom_name.upper() in ("PCS", "PC", "PIECE", "PIECES"):
            return self.env.ref("uom.product_uom_unit")
        uom = self.env["uom.uom"].search([("name", "=", uom_name)], limit=1)
        return uom or self.env.ref("uom.product_uom_unit")

    def _find_tax(self, percent, tax_use, warnings):
        percent_value = self._float(percent)
        if not percent_value:
            return self.env["account.tax"]

        suffix = "S" if tax_use == "sale" else "P"
        exact_name = "%s%% GST %s" % (self._clean(percent), suffix)
        Tax = self.env["account.tax"]
        tax = Tax.search(
            [
                ("name", "=", exact_name),
                ("type_tax_use", "=", tax_use),
                ("company_id", "in", [False, self.env.company.id]),
            ],
            limit=1,
        )
        if not tax:
            tax = Tax.search(
                [
                    ("amount", "=", percent_value),
                    ("type_tax_use", "=", tax_use),
                    ("company_id", "in", [False, self.env.company.id]),
                ],
                limit=1,
            )
        if not tax:
            if self.create_missing_taxes:
                tax = Tax.create(
                    {
                        "name": exact_name,
                        "amount": percent_value,
                        "amount_type": "percent",
                        "type_tax_use": tax_use,
                        "company_id": self.env.company.id,
                    }
                )
                warnings.append(
                    _("Created missing %(use)s tax %(tax)s.")
                    % {"use": tax_use, "tax": exact_name}
                )
            else:
                warnings.append(
                    _("No %(use)s tax found for %(percent)s%%; product tax was not set.")
                    % {"use": tax_use, "percent": self._clean(percent)}
                )
        return tax

    def _row_sale_price(self, row):
        return self._float(row.get("sale_price")) or self._float(row.get("sale_price_fallback"))

    def _row_cost(self, row):
        return self._float(row.get("cost")) or self._float(row.get("cost_fallback"))

    def _mapped_value(self, row, column):
        column = self._clean(column)
        if not column:
            return ""
        return row.get(column, "")

    def _match_column(self, fieldnames, aliases):
        normalized_fieldnames = {self._normalize_column(name): name for name in fieldnames}
        for alias in aliases:
            match = normalized_fieldnames.get(self._normalize_column(alias))
            if match:
                return match
        return ""

    def _build_preview(self, fieldnames, rows):
        lines = [
            _("Detected columns: %s") % ", ".join(fieldnames),
            "",
            _("Mapping rule: create one product template per Product Name + Design / Reference."),
            _("Variant rule: each Attribute Name creates/uses an Odoo attribute; the mapped value column creates/uses that attribute value."),
            _("Example: Attribute 1 Name 'Size' + column 'SizeName' creates Size values like XL and XXL."),
            _("Example: Attribute 2 Name 'Color' + column 'ColorName' creates Color values like Black and Red."),
            "",
            _("Preview rows:"),
        ]
        preview_columns = fieldnames[:8]
        lines.append(" | ".join(preview_columns))
        for row in rows[:5]:
            lines.append(" | ".join(self._clean(row.get(column)) for column in preview_columns))
        return "\n".join(lines)

    @classmethod
    def _default_sample_structure(cls):
        return "\n".join(
            [
                "\nRecommended CSV columns:",
                "ItemName, DesignNo, ItemCategoryName, UOM, HSNCode, SizeName, ColorName, BarCode, CurrentStock, GSTPercentageForSales, GSTPercentageForPurchase, SellRate, MRP, CostPrice, PurchasePrice",
                "",
                "Sample row:",
                "KURTI, 9001, KURTI, PCS, 620449, XL, Black, 8900012345678, 10, 5, 5, 450, 500, 300, 280",
                "",
                "Use the Download Sample CSV button to get a ready-to-fill file.",
                "",
                "Column meaning in Odoo:",
                "ItemName + DesignNo        -> Product Template name",
                "DesignNo                   -> Internal Reference",
                "ItemCategoryName           -> Product Category",
                "UOM                        -> Unit of Measure",
                "HSNCode                    -> HSN Code when the localization field is available",
                "SizeName                   -> Attribute value for Attribute 1, usually Size",
                "ColorName                  -> Attribute value for Attribute 2, usually Color",
                "BarCode                    -> Variant Barcode",
                "CurrentStock               -> On Hand Quantity at the selected stock location",
                "SellRate                   -> Sales Price",
                "MRP                        -> Sales Price fallback, used only when SellRate is empty or zero",
                "CostPrice                  -> Cost",
                "PurchasePrice              -> Cost fallback, used only when CostPrice is empty or zero",
                "GSTPercentageForSales      -> Customer Tax",
                "GSTPercentageForPurchase   -> Vendor Tax",
                "",
                "If your columns have different names, map them below.",
                "Attribute Name is the Odoo attribute to create, for example Size or Color.",
                "Attribute Value Column is the CSV column that contains values, for example XL/XXL or Black/Red.",
            ]
        )

    @classmethod
    def _default_sample_file(cls):
        return base64.b64encode(cls._sample_csv_content().encode("utf-8"))

    @staticmethod
    def _sample_csv_content():
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(
            [
                "ItemName",
                "DesignNo",
                "ItemCategoryName",
                "UOM",
                "HSNCode",
                "SizeName",
                "ColorName",
                "BarCode",
                "CurrentStock",
                "GSTPercentageForSales",
                "GSTPercentageForPurchase",
                "SellRate",
                "MRP",
                "CostPrice",
                "PurchasePrice",
            ]
        )
        writer.writerow(
            [
                "KURTI",
                "9001",
                "KURTI",
                "PCS",
                "620449",
                "XL",
                "Black",
                "8900012345678",
                "10",
                "5",
                "5",
                "450",
                "500",
                "300",
                "280",
            ]
        )
        writer.writerow(
            [
                "KURTI",
                "9001",
                "KURTI",
                "PCS",
                "620449",
                "XXL",
                "Red",
                "8900012345679",
                "6",
                "5",
                "5",
                "450",
                "500",
                "300",
                "280",
            ]
        )
        return output.getvalue()

    @staticmethod
    def _normalize_column(value):
        return "".join(char.lower() for char in (value or "") if char.isalnum())

    def _build_summary(self, stats, warnings):
        lines = [
            _("Import completed."),
            _("Product templates created: %s") % stats["templates_created"],
            _("Product templates updated: %s") % stats["templates_updated"],
            _("Variants updated: %s") % stats["variants_updated"],
            _("Generated variants archived: %s") % stats["variants_archived"],
            _("Inventory quantities applied: %s") % stats["stock_lines"],
        ]
        if warnings:
            lines.append("")
            lines.append(_("Warnings:"))
            lines.extend("- %s" % warning for warning in warnings[:20])
        return "\n".join(lines)

    def _action_open_imported_templates(self, templates):
        action = self.env["ir.actions.actions"]._for_xml_id("stock.product_template_action_product")
        action["name"] = _("Imported Products")
        action["domain"] = [("id", "in", templates.ids)]
        action["target"] = "current"
        return action

    @staticmethod
    def _clean(value):
        return (value or "").strip()

    @staticmethod
    def _float(value):
        value = (value or "").strip()
        if not value:
            return 0.0
        try:
            return float(value)
        except ValueError:
            raise UserError(_("Invalid number: %s") % value)
