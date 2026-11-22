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

from ..models.cc_wp_reports import CAROUSEL_MAX_CARDS, CAROUSEL_MIN_CARDS

MAX_MESSAGES = 200
# WhatsApp (Meta) caps how many marketing messages one person receives in a
# short time and silently drops the rest; 5 designs per send stays under it.
MAX_INDIVIDUAL_DESIGNS = 5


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
    send_mode = fields.Selection(
        [
            ("single", "One photo per design (max %s designs)" % MAX_INDIVIDUAL_DESIGNS),
            ("carousel", "One carousel message (%s-%s designs)" % (
                CAROUSEL_MIN_CARDS, CAROUSEL_MAX_CARDS)),
        ],
        string="Send as", default="single", required=True,
    )
    report_id = fields.Many2one(
        "cc.wp.reports", string="WhatsApp Template", default=_default_report_id,
        domain="[('model', '=', 'res.partner'), ('header_type', '=', 'image'), "
        "('carousel_cards', '=', 0)]",
    )
    carousel_report_id = fields.Many2one(
        "cc.wp.reports", string="Carousel Template", compute="_compute_carousel_report",
    )
    design_count = fields.Integer(compute="_compute_carousel_report")
    mode_help = fields.Text(compute="_compute_preview")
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
    @api.model
    def _carousel_reports(self):
        return self.env["cc.wp.reports"].sudo().search([
            ("model", "=", "res.partner"),
            ("carousel_cards", ">=", CAROUSEL_MIN_CARDS),
            ("carousel_cards", "<=", CAROUSEL_MAX_CARDS),
        ], order="carousel_cards, id")

    @api.depends("bundle_ids")
    def _compute_carousel_report(self):
        reports = self._carousel_reports()
        for wizard in self:
            count = len(wizard.bundle_ids)
            wizard.design_count = count
            wizard.carousel_report_id = reports.filtered(
                lambda r: r.carousel_cards == count
            )[:1]

    def _mode_problem(self):
        """Why the current selection cannot be sent, or False."""
        self.ensure_one()
        count = len(self.bundle_ids)
        if self.send_mode == "single":
            if count > MAX_INDIVIDUAL_DESIGNS:
                return _(
                    "You selected %(count)s designs. One-by-one sending allows %(max)s at a "
                    "time, because WhatsApp drops extra marketing messages to the same "
                    "customer without telling us. Remove %(extra)s, or choose "
                    "\"One carousel message\" (up to %(cmax)s).",
                    count=count, max=MAX_INDIVIDUAL_DESIGNS,
                    extra=count - MAX_INDIVIDUAL_DESIGNS, cmax=CAROUSEL_MAX_CARDS,
                )
            return False
        if count < CAROUSEL_MIN_CARDS or count > CAROUSEL_MAX_CARDS:
            return _(
                "A carousel holds %(min)s to %(max)s designs. You selected %(count)s.",
                min=CAROUSEL_MIN_CARDS, max=CAROUSEL_MAX_CARDS, count=count,
            )
        if not self.carousel_report_id:
            available = self._carousel_reports().mapped("carousel_cards")
            if available:
                return _(
                    "No carousel template is set up for %(count)s designs. WhatsApp needs "
                    "a template with exactly that many cards. Ready now: %(ready)s designs. "
                    "(Admin: WhatsApp > Configuration > Reports, filters Carousel + Archived.)",
                    count=count, ready=", ".join(str(n) for n in sorted(set(available))),
                )
            return _(
                "No carousel template is set up yet. After Interakt approves one, your "
                "admin activates it in WhatsApp > Configuration > Reports "
                "(filters: Carousel + Archived)."
            )
        missing = self.bundle_ids.filtered(lambda b: not b.image_1920)
        if missing:
            return _(
                "Every design in a carousel needs a photo. Missing: %s",
                ", ".join(missing.mapped("display_name")),
            )
        return False

    @api.depends("bundle_ids", "report_id", "send_mode")
    def _compute_preview(self):
        for wizard in self:
            bundles = wizard.bundle_ids
            count = len(bundles)
            if wizard.send_mode == "carousel":
                report = wizard.carousel_report_id.sudo()
                wizard.mode_help = _(
                    "Each customer gets ONE message with a card per design (%(count)s "
                    "selected, %(min)s-%(max)s allowed). Best for many designs.",
                    count=count, min=CAROUSEL_MIN_CARDS, max=CAROUSEL_MAX_CARDS,
                )
            else:
                report = wizard.report_id.sudo()
                wizard.mode_help = _(
                    "Each customer gets one photo message per design (%(count)s selected, "
                    "max %(max)s). WhatsApp blocks more marketing messages at once.",
                    count=count, max=MAX_INDIVIDUAL_DESIGNS,
                )
            if bundles and report:
                wizard.preview = report._render_body(
                    report.body, self._bundle_values(bundles[0])
                )
            else:
                wizard.preview = False
            problem = wizard._mode_problem() if bundles else False
            missing = bundles.filtered(lambda b: not b.image_1920)
            if not problem and missing and wizard.send_mode == "single":
                problem = _(
                    "No image, will be skipped: %s", ", ".join(missing.mapped("display_name"))
                )
            wizard.warning = problem or False

    def _make_attachment(self, bundle, partner, values):
        data = self._watermarked_jpeg(
            bundle.image_1920, partner, bundle.product_tmpl_id.name or bundle.name or ""
        )
        return self.env["ir.attachment"].sudo().create({
            "name": "design-%s-%s.jpg" % (
                str(values["design"]).replace("/", "-").replace(" ", "_"), partner.id,
            ),
            "datas": base64.b64encode(data),
            "mimetype": "image/jpeg",
            "res_model": "cc.textile.bundle",
            "res_id": bundle.id,
        })

    def action_send(self):
        self.ensure_one()
        if not self.bundle_ids or not self.partner_ids:
            raise UserError(_("Select at least one bundle and one customer."))
        problem = self._mode_problem()
        if problem:
            raise UserError(problem)
        if self.send_mode == "carousel":
            sent, skipped, failed = self._send_carousel()
        else:
            sent, skipped, failed = self._send_single()
        return self._result_notification(sent, skipped, failed)

    def _send_carousel(self):
        report = self.carousel_report_id.sudo()
        if len(self.partner_ids) > MAX_MESSAGES:
            raise UserError(_(
                "This would send %(total)s messages; the limit is %(max)s per click.",
                total=len(self.partner_ids), max=MAX_MESSAGES,
            ))
        sent = skipped = failed = 0
        bundle_values = [(bundle, self._bundle_values(bundle)) for bundle in self.bundle_ids]
        for partner in self.partner_ids:
            if not partner._whatsapp_phone():
                skipped += 1
                continue
            try:
                with self.env.cr.savepoint():
                    cards = [
                        {"attachment": self._make_attachment(bundle, partner, values),
                         "values": values}
                        for bundle, values in bundle_values
                    ]
                    message = report.send_carousel(partner, cards)
                if message and message.state != "error":
                    sent += 1
                else:
                    failed += 1
            except Exception:  # noqa: BLE001 - never crash the batch
                _logger.exception("Design carousel failed for partner %s", partner.id)
                failed += 1
        return sent, skipped, failed

    def _send_single(self):
        report = self.report_id.sudo()
        if not report:
            raise UserError(_("Select a WhatsApp template."))
        total = len(self.bundle_ids) * len(self.partner_ids)
        if total > MAX_MESSAGES:
            raise UserError(_(
                "This would send %(total)s messages; the limit is %(max)s per click. "
                "Select fewer bundles or customers.", total=total, max=MAX_MESSAGES,
            ))
        sent = skipped = failed = 0
        for bundle in self.bundle_ids:
            if not bundle.image_1920:
                skipped += len(self.partner_ids)
                continue
            values = self._bundle_values(bundle)
            for partner in self.partner_ids:
                if not partner._whatsapp_phone():
                    skipped += 1
                    continue
                try:
                    with self.env.cr.savepoint():
                        attachment = self._make_attachment(bundle, partner, values)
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
        return sent, skipped, failed

    def _result_notification(self, sent, skipped, failed):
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
