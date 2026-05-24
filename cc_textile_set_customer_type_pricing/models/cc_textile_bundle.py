from markupsafe import Markup, escape

from odoo import _, fields, models


class CCTextileBundle(models.Model):
    _inherit = "cc.textile.bundle"

    cc_textile_customer_type_price_summary = fields.Html(
        string="Customer Type Prices",
        compute="_compute_cc_textile_customer_type_price_summary",
        sanitize=False,
    )

    def action_open_cc_textile_customer_type_prices(self):
        self.ensure_one()
        price_target = self._cc_textile_customer_type_price_target()
        return price_target.action_open_cc_textile_customer_type_prices() if price_target else False

    def _compute_cc_textile_customer_type_price_summary(self):
        for bundle in self:
            price_target = bundle._cc_textile_customer_type_price_target()
            if price_target:
                bundle.cc_textile_customer_type_price_summary = (
                    price_target._cc_textile_customer_type_price_summary_html()
                )
            else:
                bundle.cc_textile_customer_type_price_summary = Markup(
                    "<div class='text-muted'>%s</div>"
                ) % escape(_("Create the bundle product before configuring customer type prices."))

    def _cc_textile_customer_type_price_target(self):
        self.ensure_one()
        return self.product_id or self.product_tmpl_id
