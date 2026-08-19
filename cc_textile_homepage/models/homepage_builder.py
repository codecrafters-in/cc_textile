from markupsafe import Markup

from odoo import _, api, models
from odoo.exceptions import UserError

# The homepage view keeps Odoo's own wrapper: `#wrap.oe_structure` is what makes
# the whole page editable (drag, drop, delete, duplicate) in the website builder.
HOMEPAGE_ARCH = Markup("""<t name="Homepage" t-name="website.homepage">
    <t t-call="website.layout" pageName.f="homepage">
        <div id="wrap" class="oe_structure">%s</div>
    </t>
</t>""")


class CcTextileHomepageBuilder(models.AbstractModel):
    """Writes the reference homepage layout into the website's homepage view.

    The layout is defined once in `cc_textile_homepage.homepage_content`, but it
    is only a *seed*: this model renders it to plain HTML and stores it on the
    page, after which the content belongs to the website editor. Nothing on the
    live page is rendered from the template any more, so an admin can rewrite
    every heading, image and link without touching the module.
    """

    _name = 'cc.textile.homepage.builder'
    _description = 'CC Textile Homepage Builder'

    def _get_render_values(self, website):
        """Resolve the dynamic-snippet filters the layout pre-wires."""
        def filter_id(xml_id):
            record = self.env.ref(xml_id, raise_if_not_found=False)
            return record.id if record else ''

        return {
            'cc_filter_newest_id': filter_id('website_sale.dynamic_filter_newest_products'),
            'cc_filter_sold_id': filter_id('website_sale.dynamic_filter_latest_sold_products'),
        }

    def _render_content(self, website):
        return self.env['ir.qweb'].with_context(website_id=website.id)._render(
            'cc_textile_homepage.homepage_content',
            self._get_render_values(website),
        )

    @api.model
    def seed(self, websites=None):
        """(Re)write the homepage of `websites` — every website when omitted."""
        websites = websites or self.env['website'].search([])
        if not websites:
            raise UserError(_("No website found to build a homepage for."))

        for website in websites:
            view = self.env['website'].with_context(
                website_id=website.id
            ).viewref('website.homepage')
            view.with_context(website_id=website.id).write({
                'arch': HOMEPAGE_ARCH % self._render_content(website),
            })
        return True

    @api.model
    def action_seed_homepage(self):
        self.seed()
        return {
            'type': 'ir.actions.act_url',
            'url': '/',
            'target': 'self',
        }
