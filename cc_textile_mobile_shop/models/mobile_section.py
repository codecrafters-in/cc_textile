from odoo import api, fields, models

SECTION_TYPES = [
    ("banner_carousel", "Banner Carousel"),
    ("category_circles", "Category Circles"),
    ("product_rail", "Product Rail (sideways)"),
    ("product_grid", "Product Grid"),
    ("price_rail", "Shop by Price"),
    ("promo_banner", "Single Banner"),
]

PRODUCT_SOURCES = [
    ("newest", "Newest"),
    ("best_sellers", "Best Sellers (last 90 days)"),
    ("discounted", "On Offer"),
    ("tag", "Product Tag"),
    ("category", "Category"),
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
]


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
        if kind == "all":
            return {"type": "all"}
        return {"type": "none"}


class CCTextileMobileSection(models.Model):
    """One block of the app's home screen, in order.

    The website homepage is editor HTML, which an app cannot render, so the
    app home is configured here instead: banners, category circles, product
    rails fed by the same sources the website snippets use, and shop-by-price.
    Products shown are always filtered through the customer's website
    visibility, so a section never leaks a product the customer can't see.
    """

    _name = "cc.textile.mobile.section"
    _description = "Mobile Shop Home Section"
    _inherit = ["cc.textile.mobile.link.mixin"]
    _order = "sequence, id"

    name = fields.Char("Title", required=True, translate=True)
    subtitle = fields.Char(translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    section_type = fields.Selection(SECTION_TYPES, required=True, default="product_rail")
    website_id = fields.Many2one("website", ondelete="cascade", help="Empty: every website.")
    customer_type_ids = fields.Many2many(
        "cc.textile.customer.type",
        string="Only for Customer Types",
        help="Empty: every customer.",
    )
    product_source = fields.Selection(PRODUCT_SOURCES, default="newest")
    product_tag_id = fields.Many2one("product.tag")
    category_id = fields.Many2one("product.public.category")
    snippet_filter_id = fields.Many2one(
        "website.snippet.filter",
        domain=[("model_name", "in", ("product.product", "product.template"))],
    )
    limit = fields.Integer(default=12)
    price_points = fields.Char(
        default="199,299,499,999",
        help="Comma-separated 'under' amounts for Shop by Price.",
    )
    image = fields.Image(max_width=1600, max_height=1600, help="Single Banner image.")
    background_color = fields.Char(help="Optional CSS colour behind the section, e.g. #FFF1F2.")
    item_ids = fields.One2many("cc.textile.mobile.section.item", "section_id", string="Items", copy=True)

    @api.model
    def _for_current_customer(self, website):
        customer_type = website._cc_textile_get_current_customer_type()
        sections = self.sudo().search([("website_id", "in", (False, website.id))])
        return sections.filtered(
            lambda section: not section.customer_type_ids
            or (customer_type and customer_type in section.customer_type_ids)
        )


class CCTextileMobileSectionItem(models.Model):
    _name = "cc.textile.mobile.section.item"
    _description = "Mobile Shop Home Section Item"
    _inherit = ["cc.textile.mobile.link.mixin"]
    _order = "sequence, id"

    section_id = fields.Many2one("cc.textile.mobile.section", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char("Title", translate=True)
    subtitle = fields.Char(translate=True)
    cta_label = fields.Char("Button Label", translate=True)
    image = fields.Image(max_width=1600, max_height=1600)
    background_color = fields.Char()
