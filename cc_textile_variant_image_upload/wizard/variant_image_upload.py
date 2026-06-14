from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class VariantImageUploadWizard(models.TransientModel):
    _name = "cc.textile.variant.image.upload.wizard"
    _description = "Mass upload images to product variants"

    variant_ids = fields.Many2many(
        "product.product",
        string="Variants",
        help="Variants selected in the list; images are applied to all of them.",
    )
    variant_count = fields.Integer(compute="_compute_variant_count")

    main_image = fields.Image(
        string="Main Variant Image",
        max_width=1920,
        max_height=1920,
        help="Set as the main image (image_variant_1920) on every selected "
        "variant. Leave empty to keep each variant's current main image.",
    )
    # Uploader: lets the user pick several image files in one shot. An onchange
    # moves each uploaded file into an ordered `extra_image_ids` line and clears
    # this field, so the picker stays an empty "Add" button.
    upload_attachment_ids = fields.Many2many(
        "ir.attachment",
        string="Add images",
        bypass_search_access=True,
        help="Pick several image files at once; they drop into the list below "
        "where you can drag them into the order you want.",
    )
    extra_image_ids = fields.One2many(
        "cc.textile.variant.image.upload.line",
        "wizard_id",
        string="Extra Variant Images",
    )
    extra_mode = fields.Selection(
        [
            ("append", "Add to existing extra images"),
            ("replace", "Replace existing extra images"),
        ],
        string="Extra images",
        default="append",
        required=True,
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        active_model = self.env.context.get("active_model")
        active_ids = self.env.context.get("active_ids") or []
        if active_model == "product.product" and active_ids and "variant_ids" in fields_list:
            res["variant_ids"] = [Command.set(active_ids)]
        return res

    @api.depends("variant_ids")
    def _compute_variant_count(self):
        for wizard in self:
            wizard.variant_count = len(wizard.variant_ids)

    @api.onchange("upload_attachment_ids")
    def _onchange_upload_attachment_ids(self):
        """Turn freshly uploaded files into ordered, reorderable image lines."""
        if not self.upload_attachment_ids:
            return
        sequence = max(self.extra_image_ids.mapped("sequence") or [0])
        new_lines = []
        for attachment in self.upload_attachment_ids:
            sequence += 10
            new_lines.append(Command.create({
                "name": attachment.name or _("Extra Image"),
                "image": attachment.datas,
                "sequence": sequence,
            }))
        # Command.create appends to the existing lines; then empty the picker.
        self.extra_image_ids = new_lines
        self.upload_attachment_ids = [Command.clear()]

    def action_apply(self):
        self.ensure_one()
        variants = self.variant_ids
        if not variants:
            raise UserError(_("Select at least one product variant first."))
        extra_lines = self.extra_image_ids.filtered("image").sorted("sequence")
        if not self.main_image and not extra_lines:
            raise UserError(_("Add a main image and/or at least one extra image to upload."))

        if self.main_image:
            # Write the variant-specific image (never the shared template image),
            # so each selected variant keeps its own picture.
            variants.write({"image_variant_1920": self.main_image})

        if extra_lines:
            if self.extra_mode == "replace":
                # One bulk unlink instead of one per variant.
                variants.product_variant_image_ids.unlink()
            # Build the per-line payload once (extra_lines is already ordered by
            # the drag-handle sequence), then create every image for every
            # variant in a single model_create_multi call.
            base_vals = [
                {
                    "name": line.name or _("Extra Image"),
                    "image_1920": line.image,
                    "sequence": (index + 1) * 10,
                }
                for index, line in enumerate(extra_lines)
            ]
            self.env["product.image"].create([
                {**vals, "product_variant_id": variant.id}
                for variant in variants
                for vals in base_vals
            ])
        return {"type": "ir.actions.act_window_close"}


class VariantImageUploadLine(models.TransientModel):
    _name = "cc.textile.variant.image.upload.line"
    _description = "Extra variant image to mass-upload"
    _order = "sequence, id"

    wizard_id = fields.Many2one(
        "cc.textile.variant.image.upload.wizard",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Name")
    image = fields.Image(string="Image", max_width=1920, max_height=1920, required=True)
