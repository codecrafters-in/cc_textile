import base64
import io
import logging

from PIL import Image, ImageOps

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount

from odoo.addons.cc_textile_website_watermark.controllers.main import (
    _WATERMARK_MAX_DIM,
    _build_watermark_text,
    _clamp,
    _draw_stock_style_watermark,
    _flatten_for_jpeg,
    _open_image,
)
from odoo.addons.cc_textile_website_watermark.models.watermark_label import (
    cc_textile_watermark_labels,
)

_logger = logging.getLogger(__name__)

MAX_MESSAGES = 200


class CcTextileDesignShareWizard(models.TransientModel):
    _name = "cc.textile.design.share.wizard"
    _description = "Share Designs on WhatsApp"

    @api.model
    def _default_bundle_ids(self):
        if self.env.context.get("active_model") == "cc.textile.bundle":
            return [(6, 0, self.env.context.get("active_ids") or [])]
        return False

    @api.model
    def _default_report_id(self):
        return self.env["cc.wp.reports"].sudo()._get_report("design_share").id or False

    bundle_ids = fields.Many2many(
        "cc.textile.bundle", string="Bundles / Sets", default=_default_bundle_ids,
    )
    partner_ids = fields.Many2many(
        "res.partner", string="Customers", domain="[('phone', '!=', False)]",
    )
    report_id = fields.Many2one(
        "cc.wp.reports", string="WhatsApp Template", default=_default_report_id,
        domain="[('model', '=', 'res.partner'), ('header_type', '=', 'image')]",
    )
    preview = fields.Text(compute="_compute_preview")
    warning = fields.Text(compute="_compute_preview")

    # ------------------------------------------------------------------
    # Bundle data helpers
    # ------------------------------------------------------------------
    @api.model
    def _bundle_design_no(self, bundle):
        design = getattr(bundle, "design_no", False)
        return design or bundle.name or "-"

    @api.model
    def _bundle_sizes(self, bundle):
        """Distinct size values across the bundle components, or '-'."""
        values = {}
        for line in bundle.line_ids:
            try:
                attrs = bundle._cc_textile_line_attribute_values(line)
            except Exception:  # noqa: BLE001 - sizes are informational only
                continue
            for attribute, value in attrs.items():
                if "size" in (attribute.name or "").lower():
                    values[value.id] = value
        if not values:
            try:
                for attribute, value in bundle._cc_textile_kit_attribute_values().items():
                    if "size" in (attribute.name or "").lower():
                        values[value.id] = value
            except Exception:  # noqa: BLE001
                pass
        ordered = sorted(values.values(), key=lambda v: (v.sequence, v.id))
        return ", ".join(v.name for v in ordered) or "-"

    @api.model
    def _bundle_price_values(self, bundle):
        currency = bundle.currency_id or self.env.company.currency_id
        price = bundle.list_price
        per_set = getattr(bundle, "price_per_set", 0.0)
        if not per_set:
            qty = sum(bundle.line_ids.mapped("quantity"))
            per_set = price / qty if qty else price
        return (
            format_amount(self.env, price, currency),
            format_amount(self.env, per_set, currency),
        )

    @api.model
    def _bundle_values(self, bundle):
        price, per_set = self._bundle_price_values(bundle)
        return {
            "design": self._bundle_design_no(bundle),
            "sizes": self._bundle_sizes(bundle),
            "price": price,
            "price_per_set": per_set,
        }

    # ------------------------------------------------------------------
    # Watermark
    # ------------------------------------------------------------------
    @api.model
    def _watermark_website(self):
        Website = self.env["website"].sudo()
        return (
            Website.search([("company_id", "in", [self.env.company.id, False])], limit=1)
            or Website.search([], limit=1)
        )

    @api.model
    def _watermarked_jpeg(self, image_b64, partner, product_name=""):
        """JPEG bytes of ``image_b64`` carrying the same label the website
        paints for ``partner`` (CSS mode label or baked-in image label)."""
        website = self._watermark_website()
        opacity = _clamp(website.cc_textile_watermark_opacity, 10, 100, 52) if website else 52
        quality = _clamp(website.cc_textile_watermark_quality, 40, 95, 78) if website else 78
        mode = website.cc_textile_watermark_mode if website else "image"
        partner = partner.sudo()
        if mode == "style":
            text = cc_textile_watermark_labels(partner.id, product_name)[0]
        else:
            text = _build_watermark_text(partner)
        _raw, image = _open_image(self.env, base64.b64decode(image_b64))
        image = ImageOps.exif_transpose(image)
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        image.thumbnail((_WATERMARK_MAX_DIM, _WATERMARK_MAX_DIM), Image.Resampling.LANCZOS)
        marked = _flatten_for_jpeg(_draw_stock_style_watermark(image, text, opacity))
        output = io.BytesIO()
        marked.save(output, format="JPEG", quality=quality, optimize=True)
        return output.getvalue()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    @api.depends("bundle_ids", "report_id")
    def _compute_preview(self):
        for wizard in self:
            bundles = wizard.bundle_ids
            report = wizard.report_id.sudo()
            if bundles and report:
                wizard.preview = report._render_body(
                    report.body, self._bundle_values(bundles[0])
                )
            else:
                wizard.preview = False
            missing = bundles.filtered(lambda b: not b.image_1920)
            wizard.warning = (
                _("No image, will be skipped: %s", ", ".join(missing.mapped("display_name")))
                if missing else False
            )

    def action_send(self):
        self.ensure_one()
        report = self.report_id.sudo()
        if not report:
            raise UserError(_("Select a WhatsApp template."))
        if not self.bundle_ids or not self.partner_ids:
            raise UserError(_("Select at least one bundle and one customer."))
        total = len(self.bundle_ids) * len(self.partner_ids)
        if total > MAX_MESSAGES:
            raise UserError(_(
                "This would send %(total)s messages; the limit is %(max)s per click. "
                "Select fewer bundles or customers.", total=total, max=MAX_MESSAGES,
            ))
        sent = skipped = failed = 0
        Attachment = self.env["ir.attachment"].sudo()
        for bundle in self.bundle_ids:
            if not bundle.image_1920:
                skipped += len(self.partner_ids)
                continue
            values = self._bundle_values(bundle)
            product_name = bundle.product_tmpl_id.name or bundle.name or ""
            for partner in self.partner_ids:
                if not partner._whatsapp_phone():
                    skipped += 1
                    continue
                try:
                    with self.env.cr.savepoint():
                        data = self._watermarked_jpeg(bundle.image_1920, partner, product_name)
                        attachment = Attachment.create({
                            "name": "design-%s-%s.jpg" % (
                                str(values["design"]).replace("/", "-").replace(" ", "_"),
                                partner.id,
                            ),
                            "datas": base64.b64encode(data),
                            "mimetype": "image/jpeg",
                            "res_model": "cc.textile.bundle",
                            "res_id": bundle.id,
                        })
                        messages = report.send(partner, values=values, attachments=attachment)
                    if messages and all(m.state != "error" for m in messages):
                        sent += 1
                    else:
                        failed += 1
                except Exception:  # noqa: BLE001 - never crash the batch
                    _logger.exception(
                        "Design share failed for bundle %s / partner %s", bundle.id, partner.id
                    )
                    failed += 1
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("WhatsApp Design Share"),
                "message": _(
                    "Sent %(sent)s, skipped %(skipped)s (no image/number), failed %(failed)s",
                    sent=sent, skipped=skipped, failed=failed,
                ),
                "type": "warning" if failed else "success",
                "sticky": False,
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
