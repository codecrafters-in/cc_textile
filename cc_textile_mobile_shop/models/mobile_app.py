"""The customer app's store settings and the config API Claude uses.

One ``cc.textile.mobile.app`` per website (in practice one, shared by every
company) holds the brand, the look, the announcement strip and the ordered
home widgets. Everything the app shows is configured here -- by hand in the
backend, with the "Quick start" button, or by Claude through
``fabtoryx_catalogue_summary`` / ``fabtoryx_apply_config`` (see
doc/claude_setup_guide.md).
"""

import base64
import binascii
import re
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain
from odoo.tools.image import base64_to_image

from .mobile_section import (
    ICONS,
    ITEM_SECTION_TYPES,
    LINK_TYPES,
    PRODUCT_SECTION_TYPES,
    PRODUCT_SOURCES,
    SECTION_TYPES,
    TILE_LAYOUTS,
)

THEME_PRESETS = [
    ("rose", "Rose"),
    ("ink", "Ink"),
    ("indigo", "Indigo"),
    ("emerald", "Emerald"),
    ("saffron", "Saffron"),
    ("plum", "Plum"),
    ("maroon", "Maroon"),
    ("custom", "Custom colour"),
]
PRESET_COLORS = {
    "rose": "#E11D48",
    "ink": "#1F2937",
    "indigo": "#4F46E5",
    "emerald": "#047857",
    "saffron": "#C2410C",
    "plum": "#86198F",
    "maroon": "#9F1239",
}
CARD_STYLES = [("portrait", "Portrait (3:4)"), ("square", "Square")]
CORNER_RADII = [("none", "Sharp"), ("small", "Slightly rounded"), ("medium", "Rounded")]
HEADER_STYLES = [("logo_name", "Logo + name"), ("logo", "Logo only"), ("name", "Name only")]

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_SECTIONS = 20
MAX_ITEMS = 12
TEXT_LIMITS = {"title": 60, "subtitle": 140, "cta_label": 24, "body": 400, "message": 120, "tagline": 80, "app_name": 40}

SECTION_TYPE_KEYS = {key for key, _label in SECTION_TYPES}
SOURCE_KEYS = {key for key, _label in PRODUCT_SOURCES} - {"snippet_filter"}
TAB_SOURCE_KEYS = SOURCE_KEYS - {"manual"}
LINK_KEYS = {key for key, _label in LINK_TYPES}
ICON_KEYS = {key for key, _label in ICONS}
TILE_KEYS = {key for key, _label in TILE_LAYOUTS}

# What each widget needs, for the guide, the validator and the summary.
WIDGET_RULES = {
    "hero": {"needs": ["title"], "items": None, "picture": True},
    "banner_carousel": {"needs": [], "items": (1, 8), "picture": False},
    "promo_banner": {"needs": [], "items": None, "picture": True},
    "text_banner": {"needs": ["title"], "items": None, "picture": False},
    "countdown": {"needs": ["title", "ends_at"], "items": None, "picture": True},
    "category_circles": {"needs": [], "items": (0, MAX_ITEMS), "picture": False},
    "category_grid": {"needs": [], "items": None, "picture": False},
    "story_circles": {"needs": [], "items": (0, MAX_ITEMS), "picture": False},
    "image_tiles": {"needs": [], "items": (2, 4), "picture": False},
    "product_carousel": {"needs": ["product_source"], "items": None, "picture": False},
    "product_rail": {"needs": ["product_source"], "items": None, "picture": False},
    "product_grid": {"needs": ["product_source"], "items": None, "picture": False},
    "product_tabs": {"needs": [], "items": (2, 4), "picture": False},
    "bundle_spotlight": {"needs": [], "items": None, "picture": False},
    "featured_product": {"needs": ["product_id"], "items": None, "picture": False},
    "recently_viewed": {"needs": [], "items": None, "picture": False},
    "price_rail": {"needs": ["price_points"], "items": None, "picture": False},
    "promises": {"needs": [], "items": (2, 4), "picture": False},
    "testimonials": {"needs": [], "items": (1, 8), "picture": False},
    "whatsapp_cta": {"needs": [], "items": None, "picture": False},
}


# Customer-facing heading when Claude / Quick start leave the title out.
DEFAULT_TITLES = {
    "promises": "Why shop with us",
    "testimonials": "What our customers say",
    "category_circles": "Shop by category",
    "category_grid": "Shop by category",
    "story_circles": "Collections",
    "image_tiles": "Explore",
    "product_carousel": "In the spotlight",
    "product_rail": "Picked for you",
    "product_grid": "Picked for you",
    "product_tabs": "Trending now",
    "bundle_spotlight": "Bundles & sets",
    "recently_viewed": "Recently viewed",
    "price_rail": "Shop by price",
    "whatsapp_cta": "Need help ordering?",
    "banner_carousel": "Highlights",
    "promo_banner": "Offer",
    "featured_product": "Pick of the week",
}


class CCTextileMobileApp(models.Model):
    _name = "cc.textile.mobile.app"
    _description = "Customer App"
    _rec_name = "display_title"

    website_id = fields.Many2one("website", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="website_id.company_id")
    display_title = fields.Char(compute="_compute_display_title")

    # brand
    app_name = fields.Char("App Name", translate=True, help="Shown in the app header. Empty: the company name.")
    tagline = fields.Char(translate=True)
    logo = fields.Image(max_width=1024, max_height=1024, help="Empty: the company logo.")
    support_whatsapp = fields.Char("Support WhatsApp", help="Shown as 'Chat with us', e.g. +919876543210.")

    # look
    theme_preset = fields.Selection(THEME_PRESETS, default="rose", required=True)
    accent_color = fields.Char(default=PRESET_COLORS["rose"], required=True)
    card_style = fields.Selection(CARD_STYLES, default="portrait", required=True)
    corner_radius = fields.Selection(CORNER_RADII, default="small", required=True)
    header_style = fields.Selection(HEADER_STYLES, default="logo_name", required=True)

    section_ids = fields.One2many("cc.textile.mobile.section", "app_id", string="Home Widgets")
    announcement_ids = fields.One2many("cc.textile.mobile.announcement", "app_id", string="Announcements")
    preview_html = fields.Html(compute="_compute_preview_html", sanitize=False)
    attention_count = fields.Integer(compute="_compute_preview_html")
    claude_prompt = fields.Text(compute="_compute_claude_prompt")

    _website_unique = models.Constraint("UNIQUE(website_id)", "The customer app is already set up for this website.")

    @api.depends("app_name", "website_id.company_id.name")
    def _compute_display_title(self):
        for app in self:
            app.display_title = app._brand_name()

    @api.depends("section_ids", "section_ids.active", "section_ids.sequence", "section_ids.name",
                 "section_ids.section_type", "section_ids.item_ids", "announcement_ids",
                 "app_name", "accent_color", "tagline")
    def _compute_preview_html(self):
        for app in self:
            config = app._export_config()
            app.preview_html = app._render_preview(config)
            app.attention_count = len(app.section_ids.filtered(lambda s: s.status != _("Shows")))

    def _compute_claude_prompt(self):
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url") or ""
        for app in self:
            app.claude_prompt = _(
                "Set up the Fabtoryx customer app for our shop.\n"
                "Odoo: %(url)s  (database: %(db)s)\n"
                "API key: <paste an Odoo API key of a user in 'Customer App Manager'>\n\n"
                "Follow cc_textile_mobile_shop/doc/claude_setup_guide.md: read the catalogue with "
                "fabtoryx_catalogue_summary, design the home screen from my brief, check it with "
                "fabtoryx_apply_config(dry_run=true), fix every error, then apply it.\n\n"
                "My brief: <describe the store, the season / sale, what to highlight, the look>",
                url=base, db=self.env.cr.dbname,
            )

    @api.onchange("theme_preset")
    def _onchange_theme_preset(self):
        if self.theme_preset in PRESET_COLORS:
            self.accent_color = PRESET_COLORS[self.theme_preset]

    @api.constrains("accent_color")
    def _check_accent_color(self):
        for app in self:
            if not HEX_RE.match(app.accent_color or ""):
                raise UserError(_("The accent colour must look like #E11D48."))

    # ── helpers ───────────────────────────────────────────────────────────────
    @api.model
    def _get_app(self, website=None):
        website = website or self.env["website"].get_current_website()
        if not website:
            website = self.env["website"].sudo().search([], limit=1)
        app = self.sudo().search([("website_id", "=", website.id)], limit=1)
        if not app and website:
            app = self.sudo().create({"website_id": website.id})
        return app

    def _brand_name(self):
        self.ensure_one()
        return self.app_name or self.website_id.company_id.name or self.website_id.name or "Fabtoryx"

    def _active_announcements(self):
        self.ensure_one()
        now = fields.Datetime.now()
        return self.announcement_ids.filtered(
            lambda a: a.active
            and (not a.date_start or a.date_start <= now)
            and (not a.date_end or a.date_end >= now)
        ).sorted(lambda a: (a.sequence, a.id))

    def _check_manager(self):
        if not self.env.su and not self.env.user.has_group("cc_textile_mobile_shop.group_app_manager"):
            raise AccessError(_("Only Customer App Managers can change the customer app."))

    def action_open_sections(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Home Widgets"),
            "res_model": "cc.textile.mobile.section",
            "view_mode": "list,form",
            "domain": [("app_id", "=", self.id)],
            "context": {"default_app_id": self.id, "active_test": False},
        }

    def action_quick_start(self):
        self.ensure_one()
        self._check_manager()
        result = self.fabtoryx_apply_config(self._quick_start_config(), mode="replace", dry_run=False)
        if not result["ok"]:
            raise UserError("\n".join(result["errors"]))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Home screen ready"),
                "message": _("Built %s widgets from your catalogue. Adjust anything you like.", result["summary"]["sections"]),
                "type": "success",
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    # ── catalogue (no request: works from the backend and JSON-2) ─────────────
    def _catalogue_domain(self):
        self.ensure_one()
        website = self.website_id
        return Domain.AND([
            [("sale_ok", "=", True), ("is_published", "=", True)],
            [("website_id", "in", [False, website.id])],
            [("company_id", "in", [False, website.company_id.id])],
        ])

    def _catalogue(self, extra=None, order="create_date desc, id desc", limit=None):
        domain = self._catalogue_domain()
        if extra:
            domain = Domain.AND([domain, extra])
        return self.env["product.template"].sudo().search(domain, order=order, limit=limit)

    # ── config API ────────────────────────────────────────────────────────────
    @api.model
    def fabtoryx_catalogue_summary(self):
        """Everything Claude needs to design the app from real data."""
        self._check_manager()
        app = self._get_app().sudo()
        Template = app.env["product.template"]
        products = app._catalogue()
        categories = app.env["product.public.category"].sudo().search([], order="sequence, name")
        category_rows = []
        for category in categories:
            in_category = app._catalogue([("public_categ_ids", "child_of", category.id)])
            if not in_category:
                continue
            category_rows.append({
                "id": category.id,
                "name": category.name,
                "parent_id": category.parent_id.id or False,
                "product_count": len(in_category),
                "has_image": bool(category.image_128),
                "products_with_image": len(in_category.filtered("image_128")),
            })
        tags = app.env["product.tag"].sudo().search([])
        tag_rows = [
            {"id": tag.id, "name": tag.name, "product_count": len(products.filtered(lambda t, tag=tag: tag in t.product_tag_ids))}
            for tag in tags
        ]
        attributes = {}
        for line in products.attribute_line_ids:
            entry = attributes.setdefault(line.attribute_id.name, set())
            entry.update(line.value_ids.mapped("name"))
        prices = products.mapped("list_price")
        bundles = products.filtered(lambda t: t.cc_textile_bundle_id)
        groups = app.env["sale.order.line"].sudo()._read_group(
            [("order_id.state", "=", "sale"), ("product_id", "!=", False), ("linked_line_id", "=", False)],
            ["product_id"], ["product_uom_qty:sum"], order="product_uom_qty:sum desc", limit=40,
        )
        best = Template.browse(list(dict.fromkeys(product.product_tmpl_id.id for product, _qty in groups)))
        best = best.filtered(lambda t: t in products)[:10]
        customer_types = app.env["cc.textile.customer.type"].sudo().search([])
        return {
            "company": app.website_id.company_id.name,
            "app_name": app._brand_name(),
            "currency": app.website_id.currency_id.name,
            "product_count": len(products),
            "products_with_image": len(products.filtered("image_128")),
            "price_range": {"min": min(prices) if prices else 0, "max": max(prices) if prices else 0},
            "bundle_count": len(bundles),
            "categories": category_rows,
            "tags": [row for row in tag_rows if row["product_count"]],
            "customer_types": [{"id": ctype.id, "name": ctype.name} for ctype in customer_types],
            "attributes": {name: sorted(values) for name, values in attributes.items()},
            "best_sellers": [{"id": t.id, "name": t.name, "price": t.list_price} for t in best],
            "newest": [
                {"id": t.id, "name": t.name, "price": t.list_price, "has_image": bool(t.image_128),
                 "is_bundle": bool(t.cc_textile_bundle_id)}
                for t in products[:20]
            ],
            "support_whatsapp": app.support_whatsapp or "",
            "palette": PRESET_COLORS,
            "widgets": {
                key: {"label": label, **{k: v for k, v in WIDGET_RULES[key].items() if k != "picture"},
                      "picture": WIDGET_RULES[key]["picture"]}
                for key, label in SECTION_TYPES
            },
            "icons": sorted(ICON_KEYS),
            "current_config": app._export_config(),
        }

    @api.model
    def fabtoryx_export_config(self):
        self._check_manager()
        return self._get_app().sudo()._export_config()

    @api.model
    def fabtoryx_apply_config(self, config, mode="replace", dry_run=True):
        """Validate ``config`` and (unless ``dry_run``) write it.

        Returns ``{ok, errors, warnings, summary, preview_html}``. Nothing is
        written when there is any error. ``mode="replace"`` archives the
        current widgets / announcements (they can be restored), ``"append"``
        adds after them.
        """
        self._check_manager()
        app = self._get_app().sudo()
        if mode not in ("replace", "append"):
            return {"ok": False, "errors": [_("mode must be 'replace' or 'append'.")], "warnings": [],
                    "summary": {}, "preview_html": ""}
        validator = _ConfigValidator(app, config)
        clean = validator.run()
        result = {
            "ok": not validator.errors,
            "errors": validator.errors,
            "warnings": validator.warnings,
            "summary": {
                "sections": len(clean.get("sections", [])),
                "announcements": len(clean.get("announcements", [])),
                "mode": mode,
                "dry_run": bool(dry_run),
            },
            "preview_html": str(app._render_preview(validator.preview_config())) if not validator.errors else "",
        }
        if validator.errors or dry_run:
            return result
        app._write_config(clean, mode)
        return result

    def _write_config(self, clean, mode):
        self.ensure_one()
        if clean.get("app"):
            self.write(clean["app"])
        if "announcements" in clean:
            if mode == "replace":
                self.announcement_ids.write({"active": False})
            start = (max(self.announcement_ids.mapped("sequence")) + 1) if mode == "append" and self.announcement_ids else 0
            for seq, vals in enumerate(clean["announcements"], start=start):
                self.env["cc.textile.mobile.announcement"].create({**vals, "app_id": self.id, "sequence": seq})
        if "sections" in clean:
            Section = self.env["cc.textile.mobile.section"].with_context(active_test=False)
            existing = Section.search([("app_id", "=", self.id)])
            if mode == "replace":
                existing.filtered("active").write({"active": False})
                start = 0
            else:
                start = (max(existing.mapped("sequence")) + 1) if existing else 0
            for seq, vals in enumerate(clean["sections"], start=start):
                Section.create({**vals, "app_id": self.id, "sequence": seq * 10 if mode == "replace" else seq})

    # ── export ────────────────────────────────────────────────────────────────
    def _export_link(self, record):
        link = record._link_payload()
        link.pop("title", None)
        return link

    def _export_config(self):
        self.ensure_one()
        sections = []
        for section in self.section_ids.sorted(lambda s: (s.sequence, s.id)):
            row = {
                "id": section.id,
                "type": section.section_type,
                "title": section.name or "",
                "subtitle": section.subtitle or "",
                "cta_label": section.cta_label or "",
                "link": self._export_link(section),
                "has_image": bool(section.image),
                "customer_type_ids": section.customer_type_ids.ids,
                "status": section.status,
            }
            if section.section_type in PRODUCT_SECTION_TYPES:
                row.update(product_source=section.product_source, limit=section.limit,
                           tag_id=section.product_tag_id.id or False, category_id=section.category_id.id or False,
                           product_ids=section.product_ids.ids)
            if section.section_type in ("category_circles", "category_grid"):
                row["category_id"] = section.category_id.id or False
            if section.section_type == "featured_product":
                row["product_id"] = section.product_id.id or False
            if section.section_type == "countdown":
                row["ends_at"] = fields.Datetime.to_string(section.ends_at) if section.ends_at else False
            if section.section_type == "price_rail":
                row["price_points"] = [float(p) for p in (section.price_points or "").split(",") if p.strip()]
            if section.section_type == "image_tiles":
                row["tile_layout"] = section.tile_layout
            if section.section_type in ITEM_SECTION_TYPES:
                row["items"] = [
                    {
                        "title": item.name or "", "subtitle": item.subtitle or "", "body": item.body or "",
                        "cta_label": item.cta_label or "", "icon": item.icon or False, "rating": item.rating or 0,
                        "product_source": item.product_source or False, "link": self._export_link(item),
                        "has_image": bool(item.image),
                    }
                    for item in section.item_ids
                ]
            sections.append(row)
        return {
            "brand": {
                "app_name": self.app_name or "",
                "resolved_name": self._brand_name(),
                "tagline": self.tagline or "",
                "support_whatsapp": self.support_whatsapp or "",
                "has_logo": bool(self.logo or self.website_id.company_id.logo),
            },
            "look": {
                "theme_preset": self.theme_preset,
                "accent_color": self.accent_color,
                "card_style": self.card_style,
                "corner_radius": self.corner_radius,
                "header_style": self.header_style,
            },
            "announcements": [
                {"message": a.message, "date_start": fields.Datetime.to_string(a.date_start) if a.date_start else False,
                 "date_end": fields.Datetime.to_string(a.date_end) if a.date_end else False}
                for a in self.announcement_ids.filtered("active").sorted(lambda a: (a.sequence, a.id))
            ],
            "sections": sections,
        }

    # ── quick start ───────────────────────────────────────────────────────────
    def _quick_start_config(self):
        """A good first home screen built only from the catalogue."""
        self.ensure_one()
        summary = self.sudo().fabtoryx_catalogue_summary()
        name = summary["app_name"]
        top = [c for c in summary["categories"] if not c["parent_id"]]
        newest = summary["newest"]
        hero_product = next((p for p in newest if p["has_image"] and not p["is_bundle"]), None) or (newest[0] if newest else None)
        sections = [{
            "type": "hero",
            "title": _("New season at %s", name)[:TEXT_LIMITS["title"]],
            "subtitle": self.tagline or _("Fresh designs, wholesale prices"),
            "cta_label": _("Shop now"),
            "link": {"type": "all"},
            **({"image": {"from": "product", "id": hero_product["id"]}} if hero_product else {}),
        }]
        if top:
            sections.append({"type": "category_circles", "title": _("Shop by category")})
        sections.append({"type": "promises", "title": _("Why shop with us"), "items": [
            {"icon": "rupee", "title": _("Wholesale prices")},
            {"icon": "truck", "title": _("Pan-India transport")},
            {"icon": "shield", "title": _("Quality checked")},
            {"icon": "chat", "title": _("WhatsApp support")},
        ]})
        sections.append({"type": "product_tabs", "title": _("Trending now"), "items": [
            {"title": _("New"), "product_source": "newest"},
            {"title": _("Best sellers"), "product_source": "best_sellers"},
            {"title": _("On offer"), "product_source": "discounted"},
        ]})
        if summary["bundle_count"]:
            sections.append({"type": "bundle_spotlight", "title": _("Bundles & sets"),
                             "subtitle": _("Ready assortments at a better price per piece"),
                             "link": {"type": "bundles"}})
        tiles = [c for c in top if c["products_with_image"] or c["has_image"]][:4]
        if len(tiles) >= 2:
            sections.append({
                "type": "image_tiles", "title": _("Explore the range"),
                "tile_layout": "one_two" if len(tiles) == 3 else "grid",
                "items": [{"title": c["name"], "link": {"type": "category", "category_id": c["id"]}} for c in tiles],
            })
        sections.append({"type": "product_grid", "title": _("Just in"), "product_source": "newest", "limit": 8,
                         "link": {"type": "all"}})
        high = summary["price_range"]["max"] or 0
        if high:
            steps = [p for p in (199, 299, 499, 999, 1999, 4999) if p < high * 1.2][:4] or [round(high)]
            sections.append({"type": "price_rail", "title": _("Shop by price"), "price_points": steps})
        sections.append({"type": "recently_viewed", "title": _("Recently viewed")})
        if self.support_whatsapp:
            sections.append({"type": "whatsapp_cta", "title": _("Need help ordering?"),
                             "subtitle": _("Chat with us on WhatsApp")})
        return {"sections": sections}

    # ── backend preview ───────────────────────────────────────────────────────
    def _render_preview(self, config):
        """A rough phone sketch of the home screen for the backend form."""
        self.ensure_one()
        accent = escape((config.get("look") or {}).get("accent_color") or self.accent_color or "#E11D48")
        name = escape((config.get("brand") or {}).get("resolved_name") or (config.get("brand") or {}).get("app_name") or self._brand_name())
        parts = [Markup(
            '<div style="max-width:340px;border:1px solid #ddd;border-radius:24px;padding:12px;'
            'font-family:system-ui,sans-serif;background:#fff">'
            '<div style="display:flex;justify-content:space-between;align-items:center;padding:4px 6px 10px">'
            '<b style="color:%s;font-size:16px">%s</b><span style="color:#999">⌕ ♡ 👜</span></div>'
        ) % (accent, name)]
        for announcement in (config.get("announcements") or [])[:1]:
            parts.append(Markup(
                '<div style="background:%s;color:#fff;font-size:11px;text-align:center;padding:4px;border-radius:4px;'
                'margin-bottom:8px">%s</div>'
            ) % (accent, escape(announcement.get("message") or "")))
        labels = dict(SECTION_TYPES)
        for section in config.get("sections") or []:
            kind = section.get("type")
            muted = section.get("status") and section.get("status") != _("Shows")
            height = {"hero": 120, "banner_carousel": 100, "promo_banner": 80, "countdown": 70, "image_tiles": 110,
                      "product_grid": 120, "featured_product": 110}.get(kind, 54)
            extra = ""
            if section.get("items"):
                extra = " · ".join((item.get("title") or item.get("icon") or "") for item in section["items"][:4])
            parts.append(Markup(
                '<div style="border:1px dashed %s;border-radius:8px;margin:6px 0;padding:8px;min-height:%spx;opacity:%s">'
                '<div style="font-size:10px;text-transform:uppercase;color:#888">%s%s</div>'
                '<div style="font-weight:600;font-size:13px">%s</div>'
                '<div style="font-size:11px;color:#666">%s</div>'
                '<div style="font-size:11px;color:%s;margin-top:4px">%s</div></div>'
            ) % (
                "#ccc" if not muted else "#f59e0b", height, "0.5" if muted else "1",
                escape(labels.get(kind, kind or "?")),
                escape(" — " + section["status"]) if muted else "",
                escape(section.get("title") or ""), escape(section.get("subtitle") or ""),
                accent, escape(extra),
            ))
        parts.append(Markup(
            '<div style="display:flex;justify-content:space-around;border-top:1px solid #eee;margin-top:8px;'
            'padding-top:8px;font-size:11px;color:#888"><span style="color:%s">Home</span><span>Categories</span>'
            '<span>Wishlist</span><span>Bag</span><span>Profile</span></div></div>'
        ) % accent)
        return Markup("").join(parts)


class CCTextileMobileAnnouncement(models.Model):
    _name = "cc.textile.mobile.announcement"
    _description = "Customer App Announcement"
    _order = "sequence, id"

    app_id = fields.Many2one("cc.textile.mobile.app", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    message = fields.Char(required=True, translate=True)
    date_start = fields.Datetime("Show From")
    date_end = fields.Datetime("Show Until")

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("app_id"):
                vals["app_id"] = self.env["cc.textile.mobile.app"]._get_app().id
        return super().create(vals_list)


class _ConfigValidator:
    """Turns Claude's JSON into clean ORM values, collecting every problem."""

    def __init__(self, app, config):
        self.app = app
        self.env = app.env
        self.config = config if isinstance(config, dict) else {}
        self.errors = []
        self.warnings = []
        if not isinstance(config, dict):
            self.errors.append(_("config must be a JSON object."))
        self._catalogue_ids = None
        self._preview_sections = []

    # helpers
    def _err(self, where, message):
        self.errors.append(f"{where}: {message}")

    def _text(self, where, value, key, required=False):
        if value in (None, False, ""):
            if required:
                self._err(where, _("'%s' is required.", key))
            return False
        if not isinstance(value, str):
            self._err(where, _("'%s' must be text.", key))
            return False
        value = value.strip()
        limit = TEXT_LIMITS.get(key)
        if limit and len(value) > limit:
            self._err(where, _("'%(key)s' is %(n)s characters; keep it to %(limit)s.", key=key, n=len(value), limit=limit))
        return value

    def _visible_ids(self):
        if self._catalogue_ids is None:
            self._catalogue_ids = set(self.app._catalogue().ids)
        return self._catalogue_ids

    def _product(self, where, value, key="product_id"):
        try:
            product_id = int(value)
        except (TypeError, ValueError):
            self._err(where, _("'%s' must be a product id.", key))
            return False
        if product_id not in self._visible_ids():
            self._err(where, _("product %s does not exist or is not published.", product_id))
            return False
        return product_id

    def _record(self, where, model, value, key, label):
        try:
            record_id = int(value)
        except (TypeError, ValueError):
            self._err(where, _("'%(key)s' must be a %(label)s id.", key=key, label=label))
            return False
        if not self.env[model].sudo().browse(record_id).exists():
            self._err(where, _("%(label)s %(id)s does not exist.", label=label, id=record_id))
            return False
        return record_id

    def _datetime(self, where, value, key):
        if not value:
            return False
        try:
            return fields.Datetime.to_datetime(str(value).replace("T", " ").replace("Z", "")[:19])
        except ValueError:
            self._err(where, _("'%s' must look like 2026-11-05 23:59:00 (UTC).", key))
            return False

    def _image(self, where, value):
        """``{"data": base64}`` -> image bytes; ``{"from": "product"|"category", "id"}``."""
        if not value:
            return {}
        if not isinstance(value, dict):
            self._err(where, _("'image' must be an object."))
            return {}
        if value.get("from") == "product":
            product_id = self._product(where, value.get("id"), "image.id")
            return {"image_product_id": product_id} if product_id else {}
        if value.get("from") == "category":
            category_id = self._record(where, "product.public.category", value.get("id"), "image.id", "category")
            category = self.env["product.public.category"].sudo().browse(category_id) if category_id else None
            if category and not category.image_1920:
                self.warnings.append(f"{where}: " + _("category %s has no image; the app will use a product photo.", category_id))
            return {"image": category.image_1920} if category and category.image_1920 else {}
        if value.get("data"):
            raw = str(value["data"]).split(",", 1)[-1]
            try:
                decoded = base64.b64decode(raw, validate=True)
            except (binascii.Error, ValueError):
                self._err(where, _("image data is not valid base64."))
                return {}
            if len(decoded) > MAX_IMAGE_BYTES:
                self._err(where, _("image is larger than 5 MB."))
                return {}
            try:
                base64_to_image(raw)
            except UserError:
                self._err(where, _("image data is not a picture (use JPEG, PNG or WebP)."))
                return {}
            return {"image": raw.encode()}
        if value.get("url"):
            self._err(where, _("remote image URLs are not fetched; send base64 'data' or {'from': 'product', 'id': ...}."))
            return {}
        self._err(where, _("'image' needs 'data' or 'from'."))
        return {}

    def _link(self, where, link):
        if not link:
            return {"link_type": "none"}
        if not isinstance(link, dict) or link.get("type") not in LINK_KEYS:
            self._err(where, _("link.type must be one of %s.", ", ".join(sorted(LINK_KEYS))))
            return {"link_type": "none"}
        kind = link["type"]
        vals = {"link_type": kind}
        if kind == "category":
            vals["link_category_id"] = self._record(where, "product.public.category", link.get("category_id"), "link.category_id", "category")
        elif kind == "tag":
            vals["link_tag_id"] = self._record(where, "product.tag", link.get("tag_id"), "link.tag_id", "tag")
        elif kind == "search":
            vals["link_query"] = self._text(where, link.get("query"), "link.query", required=True)
        elif kind == "price":
            try:
                vals["link_min_price"] = float(link.get("min_price") or 0)
                vals["link_max_price"] = float(link.get("max_price") or 0)
            except (TypeError, ValueError):
                self._err(where, _("link prices must be numbers."))
        elif kind == "product":
            vals["link_product_tmpl_id"] = self._product(where, link.get("product_id"), "link.product_id")
        return vals

    # main
    def run(self):
        if self.errors:
            return {}
        clean = {}
        brand = self.config.get("brand")
        look = self.config.get("look")
        app_vals = {}
        if brand is not None:
            if not isinstance(brand, dict):
                self._err("brand", _("must be an object."))
            else:
                for key in ("app_name", "tagline"):
                    if key in brand:
                        app_vals[key] = self._text("brand", brand[key], key)
                if "support_whatsapp" in brand:
                    number = str(brand["support_whatsapp"] or "").strip()
                    if number and not re.match(r"^\+?[0-9 ]{8,16}$", number):
                        self._err("brand", _("support_whatsapp must be a phone number like +919876543210."))
                    app_vals["support_whatsapp"] = number or False
                if brand.get("logo"):
                    image = self._image("brand.logo", brand["logo"])
                    if "image" in image:
                        app_vals["logo"] = image["image"]
                    elif image:
                        self._err("brand.logo", _("the logo must be uploaded as base64 'data'."))
        if look is not None:
            if not isinstance(look, dict):
                self._err("look", _("must be an object."))
            else:
                choices = {
                    "theme_preset": {key for key, _l in THEME_PRESETS},
                    "card_style": {key for key, _l in CARD_STYLES},
                    "corner_radius": {key for key, _l in CORNER_RADII},
                    "header_style": {key for key, _l in HEADER_STYLES},
                }
                for key, allowed in choices.items():
                    if key in look:
                        if look[key] not in allowed:
                            self._err("look", _("%(key)s must be one of %(allowed)s.", key=key, allowed=", ".join(sorted(allowed))))
                        else:
                            app_vals[key] = look[key]
                if look.get("theme_preset") in PRESET_COLORS and "accent_color" not in look:
                    app_vals["accent_color"] = PRESET_COLORS[look["theme_preset"]]
                if "accent_color" in look:
                    color = str(look["accent_color"] or "")
                    if not HEX_RE.match(color):
                        self._err("look", _("accent_color must look like #9F1239."))
                    else:
                        app_vals["accent_color"] = color.upper()
                        if color.upper() not in {c.upper() for c in PRESET_COLORS.values()}:
                            app_vals.setdefault("theme_preset", "custom")
                            self.warnings.append(_("look: accent_color is not from the palette; check it reads well on white."))
        if app_vals:
            clean["app"] = app_vals

        announcements = self.config.get("announcements")
        if announcements is not None:
            if not isinstance(announcements, list) or len(announcements) > 5:
                self._err("announcements", _("must be a list of at most 5."))
            else:
                rows = []
                for index, row in enumerate(announcements):
                    where = f"announcements[{index}]"
                    row = row if isinstance(row, dict) else {"message": row}
                    vals = {
                        "message": self._text(where, row.get("message"), "message", required=True),
                        "date_start": self._datetime(where, row.get("date_start"), "date_start"),
                        "date_end": self._datetime(where, row.get("date_end"), "date_end"),
                    }
                    if vals["date_start"] and vals["date_end"] and vals["date_end"] < vals["date_start"]:
                        self._err(where, _("date_end is before date_start."))
                    rows.append(vals)
                clean["announcements"] = rows

        sections = self.config.get("sections")
        if sections is not None:
            if not isinstance(sections, list):
                self._err("sections", _("must be a list."))
            elif len(sections) > MAX_SECTIONS:
                self._err("sections", _("at most %s widgets.", MAX_SECTIONS))
            else:
                clean["sections"] = [vals for vals in (self._section(i, s) for i, s in enumerate(sections)) if vals]
                kinds = [s.get("type") for s in sections if isinstance(s, dict)]
                if kinds.count("countdown") > 1:
                    self.warnings.append(_("More than one countdown competes for attention; keep one."))
                if kinds and kinds[0] not in ("hero", "banner_carousel", "category_circles", "story_circles"):
                    self.warnings.append(_("Start the home screen with a hero, banner carousel or category circles."))
        unknown = set(self.config) - {"brand", "look", "announcements", "sections"}
        if unknown:
            self.warnings.append(_("Ignored unknown keys: %s", ", ".join(sorted(unknown))))
        return clean

    def _section(self, index, section):
        where = f"sections[{index}]"
        if not isinstance(section, dict):
            self._err(where, _("must be an object."))
            return None
        kind = section.get("type")
        if kind not in SECTION_TYPE_KEYS:
            self._err(where, _("type must be one of %s.", ", ".join(sorted(SECTION_TYPE_KEYS))))
            return None
        where = f"{where} ({kind})"
        rules = WIDGET_RULES[kind]
        vals = {
            "section_type": kind,
            "name": self._text(where, section.get("title"), "title", required="title" in rules["needs"])
            or DEFAULT_TITLES.get(kind, dict(SECTION_TYPES)[kind]),
            "subtitle": self._text(where, section.get("subtitle"), "subtitle"),
            "cta_label": self._text(where, section.get("cta_label"), "cta_label"),
            "background_color": False,
        }
        if section.get("background_color"):
            if HEX_RE.match(str(section["background_color"])):
                vals["background_color"] = section["background_color"]
            else:
                self._err(where, _("background_color must look like #FFF1F2."))
        vals.update(self._link(where, section.get("link")))
        if section.get("customer_type_ids"):
            ids = [self._record(where, "cc.textile.customer.type", cid, "customer_type_ids", "customer type")
                   for cid in section["customer_type_ids"]]
            vals["customer_type_ids"] = [(6, 0, [cid for cid in ids if cid])]
        if rules["picture"]:
            vals.update(self._image(where, section.get("image")))
        elif section.get("image"):
            self.warnings.append(f"{where}: " + _("this widget does not show a picture; image ignored."))

        if kind in PRODUCT_SECTION_TYPES:
            source = section.get("product_source") or ("bundles" if kind == "bundle_spotlight" else None)
            if source not in SOURCE_KEYS:
                self._err(where, _("product_source must be one of %s.", ", ".join(sorted(SOURCE_KEYS))))
            vals["product_source"] = source if source in SOURCE_KEYS else "newest"
            if source == "tag":
                vals["product_tag_id"] = self._record(where, "product.tag", section.get("tag_id"), "tag_id", "tag")
            if source == "category":
                vals["category_id"] = self._record(where, "product.public.category", section.get("category_id"), "category_id", "category")
            if source == "manual":
                ids = [self._product(where, pid, "product_ids") for pid in (section.get("product_ids") or [])]
                ids = [pid for pid in ids if pid]
                if not ids:
                    self._err(where, _("'manual' needs product_ids."))
                vals["product_ids"] = [(6, 0, ids)]
            try:
                vals["limit"] = max(2, min(int(section.get("limit") or 12), 40))
            except (TypeError, ValueError):
                self._err(where, _("limit must be a number."))
        if kind in ("category_circles", "category_grid") and section.get("category_id"):
            vals["category_id"] = self._record(where, "product.public.category", section["category_id"], "category_id", "category")
        if kind == "featured_product":
            if section.get("product_id"):
                vals["product_id"] = self._product(where, section["product_id"])
            else:
                self._err(where, _("'product_id' is required."))
        if kind == "countdown":
            ends_at = self._datetime(where, section.get("ends_at"), "ends_at")
            if not ends_at:
                if not section.get("ends_at"):
                    self._err(where, _("'ends_at' is required."))
            elif ends_at <= fields.Datetime.now():
                self._err(where, _("ends_at is in the past."))
            vals["ends_at"] = ends_at
        if kind == "price_rail":
            points = section.get("price_points") or []
            try:
                points = [float(p) for p in points if float(p) > 0]
            except (TypeError, ValueError):
                points = []
            if not 1 <= len(points) <= 6:
                self._err(where, _("price_points must be 1-6 positive numbers."))
            vals["price_points"] = ",".join(str(int(p)) if float(p).is_integer() else str(p) for p in points)
        if kind == "image_tiles":
            layout = section.get("tile_layout") or "grid"
            if layout not in TILE_KEYS:
                self._err(where, _("tile_layout must be 'grid' or 'one_two'."))
            vals["tile_layout"] = layout if layout in TILE_KEYS else "grid"
        if kind == "whatsapp_cta" and not (self.app.support_whatsapp or (self.config.get("brand") or {}).get("support_whatsapp")):
            self.warnings.append(f"{where}: " + _("no support WhatsApp number is set; the card will be hidden."))

        items = section.get("items")
        if rules["items"]:
            low, high = rules["items"]
            items = items if isinstance(items, list) else []
            if not low <= len(items) <= high:
                self._err(where, _("needs %(low)s-%(high)s items.", low=low, high=high))
            vals["item_ids"] = [(0, 0, row) for row in (self._item(where, kind, i, it) for i, it in enumerate(items[:high])) if row]
        elif items:
            self.warnings.append(f"{where}: " + _("this widget has no items; items ignored."))
        self._preview_sections.append({
            "type": kind, "title": vals["name"], "subtitle": vals.get("subtitle") or "",
            "items": [{"title": (row[2].get("name") or row[2].get("icon") or "")} for row in vals.get("item_ids", [])],
        })
        return vals

    def _item(self, where, kind, index, item):
        where = f"{where}.items[{index}]"
        if not isinstance(item, dict):
            self._err(where, _("must be an object."))
            return None
        vals = {
            "name": self._text(where, item.get("title"), "title",
                               required=kind in ("image_tiles", "product_tabs", "promises", "story_circles", "testimonials")),
            "subtitle": self._text(where, item.get("subtitle"), "subtitle"),
            "body": self._text(where, item.get("body"), "body", required=kind == "testimonials"),
            "cta_label": self._text(where, item.get("cta_label"), "cta_label"),
            "sequence": index,
        }
        vals.update(self._link(where, item.get("link")))
        if kind in ("image_tiles", "story_circles") and vals["link_type"] == "none":
            self._err(where, _("needs a link (where the tile goes)."))
        if kind in ("banner_carousel", "image_tiles", "story_circles", "category_circles"):
            image = self._image(where, item.get("image"))
            vals.update(image)
        if kind == "banner_carousel" and not (vals.get("name") or vals.get("image") or vals.get("image_product_id")):
            self._err(where, _("a slide needs a title or an image."))
        if kind == "promises":
            if item.get("icon") not in ICON_KEYS:
                self._err(where, _("icon must be one of %s.", ", ".join(sorted(ICON_KEYS))))
            vals["icon"] = item.get("icon") if item.get("icon") in ICON_KEYS else False
        if kind == "testimonials":
            try:
                rating = int(item.get("rating") or 5)
            except (TypeError, ValueError):
                rating = 0
            if not 1 <= rating <= 5:
                self._err(where, _("rating must be 1-5."))
            vals["rating"] = rating
        if kind == "product_tabs":
            source = item.get("product_source")
            if source not in TAB_SOURCE_KEYS:
                self._err(where, _("product_source must be one of %s.", ", ".join(sorted(TAB_SOURCE_KEYS))))
            vals["product_source"] = source if source in TAB_SOURCE_KEYS else False
            if source == "tag" and not vals.get("link_tag_id"):
                self._err(where, _("a 'tag' tab needs link {type: 'tag', tag_id}."))
            if source == "category" and not vals.get("link_category_id"):
                self._err(where, _("a 'category' tab needs link {type: 'category', category_id}."))
        return vals

    def preview_config(self):
        look = dict(self.config.get("look") or {})
        if look.get("theme_preset") in PRESET_COLORS and not look.get("accent_color"):
            look["accent_color"] = PRESET_COLORS[look["theme_preset"]]
        brand = dict(self.config.get("brand") or {})
        brand.setdefault("resolved_name", brand.get("app_name") or self.app._brand_name())
        return {
            "brand": brand,
            "look": look,
            "announcements": [a if isinstance(a, dict) else {"message": a} for a in (self.config.get("announcements") or [])],
            "sections": self._preview_sections,
        }
