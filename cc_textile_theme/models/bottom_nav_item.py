from odoo import api, fields, models


class CcTextileBottomNavItem(models.Model):
    """One icon in the mobile bottom navigation bar.

    The bar (rendered in ``views/layout.xml``) iterates the active records of
    this model ordered by ``sequence``, so an admin can add/remove/reorder
    items and pick the icon + link for each one without touching code.
    """

    _name = "cc.textile.bottom.nav.item"
    _description = "CC Textile Mobile Bottom Nav Item"
    _order = "sequence, id"

    # Preset link targets that resolve to a fixed path; ``url`` covers the rest.
    _LINK_TYPE_PATHS = {
        "home": "/",
        "shop": "/shop",
        "cart": "/shop/cart",
        "profile": "/my",
    }

    name = fields.Char(string="Label", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    icon_type = fields.Selection(
        [("fa", "Font Awesome icon"), ("image", "Image")],
        string="Icon type",
        default="fa",
        required=True,
    )
    fa_icon = fields.Char(
        string="Font Awesome class",
        default="fa-circle",
        help="e.g. fa-home, fa-shopping-bag, fa-whatsapp. Used when Icon type is "
        "Font Awesome.",
    )
    image = fields.Image(string="Icon image", help="Used when Icon type is Image.")

    link_type = fields.Selection(
        [
            ("home", "Home"),
            ("shop", "Shop / Category"),
            ("cart", "Cart"),
            ("profile", "Profile"),
            ("whatsapp", "WhatsApp (paste wa.me URL)"),
            ("url", "Custom URL"),
        ],
        string="Link",
        default="url",
        required=True,
    )
    url = fields.Char(
        string="URL",
        help="Used for Custom URL and WhatsApp links (e.g. https://wa.me/9199...).",
    )
    href = fields.Char(string="Resolved link", compute="_compute_href")

    show_cart_badge = fields.Boolean(
        string="Show cart badge",
        help="Render the live cart-quantity badge on this item (use on the Cart "
        "item).",
    )

    website_id = fields.Many2one(
        "website",
        string="Website",
        ondelete="cascade",
        help="Leave empty to show on all websites.",
    )

    @api.depends("link_type", "url")
    def _compute_href(self):
        for item in self:
            if item.link_type in self._LINK_TYPE_PATHS:
                item.href = self._LINK_TYPE_PATHS[item.link_type]
            else:  # whatsapp / url
                item.href = item.url or "#"
