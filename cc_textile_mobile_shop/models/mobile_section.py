from odoo import _, api, fields, models

SECTION_TYPES = [
    ("hero", "Hero Banner"),
    ("banner_carousel", "Banner Carousel"),
    ("promo_banner", "Single Banner"),
    ("text_banner", "Text Banner"),
    ("countdown", "Sale Countdown"),
    ("category_circles", "Category Circles"),
    ("category_grid", "Category Grid"),
    ("story_circles", "Story Circles"),
    ("image_tiles", "Image Tiles"),
    ("product_carousel", "Product Carousel (sliding)"),
    ("product_rail", "Product Rail (sideways)"),
    ("product_grid", "Product Grid"),
    ("product_tabs", "Product Tabs"),
    ("bundle_spotlight", "Bundle Spotlight"),
    ("featured_product", "Featured Product"),
    ("recently_viewed", "Recently Viewed"),
    ("price_rail", "Shop by Price"),
    ("promises", "Promises / Why Us"),
    ("testimonials", "Testimonials"),
    ("whatsapp_cta", "WhatsApp Help Card"),
]

# Widgets whose products come from a product source.
PRODUCT_SECTION_TYPES = ("product_rail", "product_grid", "bundle_spotlight", "product_carousel")
# Widgets configured with items (tiles, slides, tabs, quotes...).
ITEM_SECTION_TYPES = (
    "banner_carousel", "category_circles", "story_circles", "image_tiles",
    "product_tabs", "promises", "testimonials",
)
# Widgets that show one big picture; without one the app falls back to a
# product photo, then to a text card.
PICTURE_SECTION_TYPES = ("hero", "promo_banner", "countdown")

PRODUCT_SOURCES = [
    ("newest", "Newest"),
    ("best_sellers", "Best Sellers (last 90 days)"),
    ("discounted", "On Offer"),
    ("bundles", "Bundles"),
    ("tag", "Product Tag"),
    ("category", "Category"),
    ("manual", "Hand-picked Products"),
    ("snippet_filter", "Website Dynamic Filter"),
]

LINK_TYPES = [
    ("none", "No Link"),
    ("all", "All Products"),
    ("category", "Category"),
    ("tag", "Product Tag"),
    ("search", "Search Text"),
    ("price", "Price Range"),
    ("product", "Product"),
    ("bundles", "All Bundles"),
]

ICONS = [
    ("truck", "Truck / Delivery"),
    ("tag", "Price Tag"),
    ("rupee", "Rupee"),
    ("shield", "Shield / Trust"),
    ("refresh", "Returns"),
    ("star", "Star / Quality"),
    ("chat", "Chat / Support"),
    ("box", "Box / Packing"),
    ("clock", "Clock / Fast"),
    ("award", "Award"),
    ("sparkles", "Sparkles / New"),
    ("layers", "Layers / Bundles"),
]

TILE_LAYOUTS = [("grid", "2 × 2 grid"), ("one_two", "1 large + 2 small")]


class CCTextileMobileLinkMixin(models.AbstractModel):
    """Where a tap on a banner / tile / "View all" takes the customer."""

    _name = "cc.textile.mobile.link.mixin"
    _description = "Mobile Shop Link"

    link_type = fields.Selection(LINK_TYPES, default="none", required=True)
    link_category_id = fields.Many2one("product.public.category", string="Link Category")
    link_tag_id = fields.Many2one("product.tag", string="Link Tag")
    link_query = fields.Char("Search Text")
    link_min_price = fields.Float("Min Price")
    link_max_price = fields.Float("Max Price")
    link_product_tmpl_id = fields.Many2one("product.template", string="Link Product")

    def _link_payload(self):
        self.ensure_one()
        kind = self.link_type or "none"
        if kind == "category" and self.link_category_id:
            return {"type": "category", "category_id": self.link_category_id.id, "title": self.link_category_id.name}
        if kind == "tag" and self.link_tag_id:
            return {"type": "tag", "tag_id": self.link_tag_id.id, "title": self.link_tag_id.name}
        if kind == "search" and self.link_query:
            return {"type": "search", "query": self.link_query}
        if kind == "price":
            return {"type": "price", "min_price": self.link_min_price or 0, "max_price": self.link_max_price or 0}
        if kind == "product" and self.link_product_tmpl_id:
            return {"type": "product", "product_tmpl_id": self.link_product_tmpl_id.id}
        if kind == "bundles":
            return {"type": "bundles", "title": _("Bundles")}
        if kind == "all":
            return {"type": "all"}
        return {"type": "none"}


class CCTextileMobileSection(models.Model):
    """One widget of the app's home screen, in order.

    The website homepage is editor HTML, which an app cannot render, so the
    app home is configured here instead. Products shown are always filtered
    through the customer's website visibility, so a widget never leaks a
    product the customer can't see. See doc/customer_app.md.
    """

    _name = "cc.textile.mobile.section"
    _description = "Mobile Shop Home Section"
    _inherit = ["cc.textile.mobile.link.mixin"]
    _order = "sequence, id"

    app_id = fields.Many2one("cc.textile.mobile.app", ondelete="cascade", index=True)
    name = fields.Char("Title", required=True, translate=True)
    subtitle = fields.Char(translate=True)
    cta_label = fields.Char("Button Label", translate=True, help="Hero / countdown / text banner button.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    section_type = fields.Selection(SECTION_TYPES, required=True, default="product_rail")
    website_id = fields.Many2one("website", ondelete="cascade", help="Kept for compatibility; the app record decides the website.")
    customer_type_ids = fields.Many2many(
        "cc.textile.customer.type",
        string="Only for Customer Types",
        help="Empty: every customer.",
    )
    product_source = fields.Selection(PRODUCT_SOURCES, default="newest")
    product_tag_id = fields.Many2one("product.tag")
    category_id = fields.Many2one(
        "product.public.category",
        help="Product source 'Category', or the parent whose sub-categories a category widget shows.",
    )
    product_ids = fields.Many2many("product.template", string="Hand-picked Products")
    product_id = fields.Many2one("product.template", string="Featured Product")
    snippet_filter_id = fields.Many2one(
        "website.snippet.filter",
        domain=[("model_name", "in", ("product.product", "product.template"))],
    )
    limit = fields.Integer(default=12)
    price_points = fields.Char(
        default="199,299,499,999",
        help="Comma-separated 'under' amounts for Shop by Price.",
    )
    ends_at = fields.Datetime("Ends At", help="Countdown end. The widget hides itself afterwards.")
    tile_layout = fields.Selection(TILE_LAYOUTS, default="grid")
    image = fields.Image(max_width=1600, max_height=1600, help="Hero / single banner / countdown picture.")
    image_product_id = fields.Many2one(
        "product.template", string="Picture From Product",
        help="Use this product's photo (watermarked per customer) when no picture is uploaded.",
    )
    background_color = fields.Char(help="Optional CSS colour behind the section, e.g. #FFF1F2.")
    item_ids = fields.One2many("cc.textile.mobile.section.item", "section_id", string="Items", copy=True)
    status = fields.Char(compute="_compute_status", help="Whether the widget shows in the app, and why not.")

    @api.model_create_multi
    def create(self, vals_list):
        app = None
        for vals in vals_list:
            if not vals.get("app_id"):
                app = app or self.env["cc.textile.mobile.app"]._get_app()
                vals["app_id"] = app.id
        return super().create(vals_list)

    @api.depends("active", "section_type", "ends_at", "image", "item_ids", "product_source",
                 "product_tag_id", "category_id", "product_ids", "product_id", "price_points")
    def _compute_status(self):
        now = fields.Datetime.now()
        for section in self:
            section.status = section._problem(now) or _("Shows")

    def _problem(self, now=None):
        """Why this widget would not show (config-wise), or ''."""
        self.ensure_one()
        now = now or fields.Datetime.now()
        kind = self.section_type
        if not self.active:
            return _("Hidden: archived")
        if kind == "countdown" and (not self.ends_at or self.ends_at <= now):
            return _("Hidden: countdown has ended")
        if kind in PRODUCT_SECTION_TYPES:
            if self.product_source == "tag" and not self.product_tag_id:
                return _("Needs a product tag")
            if self.product_source == "category" and not self.category_id:
                return _("Needs a category")
            if self.product_source == "manual" and not self.product_ids:
                return _("Needs hand-picked products")
        if kind == "featured_product" and not self.product_id:
            return _("Needs a product")
        if kind in ("image_tiles", "product_tabs", "promises", "testimonials") and not self.item_ids:
            return _("Needs items")
        if kind == "banner_carousel" and not self.item_ids:
            return _("Needs slides")
        return ""

    @api.model
    def _for_current_customer(self, website):
        app = self.env["cc.textile.mobile.app"]._get_app(website)
        customer_type = website._cc_textile_get_current_customer_type()
        sections = app.sudo().section_ids
        return sections.filtered(
            lambda section: not section.customer_type_ids
            or (customer_type and customer_type in section.customer_type_ids)
        )


class CCTextileMobileSectionItem(models.Model):
    """A slide, tile, story, tab, promise or testimonial of a widget."""

    _name = "cc.textile.mobile.section.item"
    _description = "Mobile Shop Home Section Item"
    _inherit = ["cc.textile.mobile.link.mixin"]
    _order = "sequence, id"

    section_id = fields.Many2one("cc.textile.mobile.section", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char("Title", translate=True, help="Testimonials: the customer's name.")
    subtitle = fields.Char(translate=True, help="Testimonials: shop / city.")
    body = fields.Text(translate=True, help="Testimonial quote, or a longer line for promises.")
    cta_label = fields.Char("Button Label", translate=True)
    icon = fields.Selection(ICONS, help="Promises: the icon shown.")
    rating = fields.Integer(help="Testimonials: 1-5 stars.")
    product_source = fields.Selection(
        [source for source in PRODUCT_SOURCES if source[0] not in ("manual", "snippet_filter")],
        help="Product tabs: what this tab lists. 'Tag' / 'Category' use the link tag / category.",
    )
    image = fields.Image(max_width=1600, max_height=1600)
    image_product_id = fields.Many2one(
        "product.template", string="Picture From Product",
        help="Use this product's photo (watermarked per customer) when no picture is uploaded.",
    )
    background_color = fields.Char()
