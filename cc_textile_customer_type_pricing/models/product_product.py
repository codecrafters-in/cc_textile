from markupsafe import Markup, escape

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount


class ProductProduct(models.Model):
    _inherit = "product.product"

    cc_textile_customer_type_price_summary = fields.Html(
        string="Customer Type Prices",
        compute="_compute_cc_textile_customer_type_price_summary",
        sanitize=False,
    )

    def action_open_cc_textile_customer_type_prices(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Customer Type Prices"),
            "res_model": "cc.textile.customer.type.price.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_product_id": self.id,
                "default_product_tmpl_id": self.product_tmpl_id.id,
            },
        }

    def _compute_cc_textile_customer_type_price_summary(self):
        for product in self:
            product.cc_textile_customer_type_price_summary = product._cc_textile_customer_type_price_summary_html()

    def _cc_textile_customer_type_price_summary_html(self):
        self.ensure_one()
        rows = self._cc_textile_customer_type_price_rows()
        if not rows:
            return Markup(
                "<div class='text-muted'>%s</div>"
            ) % escape(_("Create customer types to configure product prices."))

        body = Markup("")
        for row in rows:
            price = row["price_display"] or Markup("<span class='text-muted'>%s</span>") % escape("--")
            status_class = "text-success" if row["status_key"] in ("variant_set", "inherited") else "text-muted"
            if row["status_key"] == "missing_pricelist":
                status_class = "text-danger"
            body += Markup(
                """
                <tr>
                    <td>%s</td>
                    <td>%s</td>
                    <td class="text-end">%s</td>
                    <td><span class="%s">%s</span></td>
                </tr>
                """
            ) % (
                escape(row["customer_type_name"]),
                escape(row["pricelist_name"] or "--"),
                price,
                escape(status_class),
                escape(row["status"]),
            )

        return Markup(
            """
            <div class="o_cc_textile_customer_type_price_summary">
                <table class="table table-sm table-hover mb-0">
                    <thead>
                        <tr>
                            <th>%s</th>
                            <th>%s</th>
                            <th class="text-end">%s</th>
                            <th>%s</th>
                        </tr>
                    </thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            """
        ) % (
            escape(_("Customer Type")),
            escape(_("Pricelist")),
            escape(_("Price")),
            escape(_("Status")),
            body,
        )

    def _cc_textile_customer_type_price_rows(self):
        self.ensure_one()
        customer_types = self.env["cc.textile.customer.type"].search([("active", "=", True)])
        variant_rules = self.env["product.pricelist.item"].search(
            self._cc_textile_managed_customer_type_price_domain(customer_types)
        )
        template_rules = self.env["product.pricelist.item"].search(
            self.product_tmpl_id._cc_textile_managed_customer_type_price_domain(customer_types)
        )

        variant_rules_by_key = {}
        for rule in variant_rules.sorted(lambda item: item.id, reverse=True):
            variant_rules_by_key.setdefault((rule.cc_textile_customer_type_id.id, rule.pricelist_id.id), rule)

        template_rules_by_key = {}
        for rule in template_rules.sorted(lambda item: item.id, reverse=True):
            template_rules_by_key.setdefault((rule.cc_textile_customer_type_id.id, rule.pricelist_id.id), rule)

        rows = []
        for customer_type in customer_types:
            pricelist = customer_type.pricelist_id
            variant_rule = variant_rules_by_key.get((customer_type.id, pricelist.id)) if pricelist else False
            template_rule = template_rules_by_key.get((customer_type.id, pricelist.id)) if pricelist else False
            effective_rule = variant_rule or template_rule

            if not pricelist:
                status_key = "missing_pricelist"
                status = _("Missing Pricelist")
                price_display = False
            elif variant_rule:
                status_key = "variant_set"
                status = _("Variant Set")
                price_display = format_amount(self.env, variant_rule.fixed_price, pricelist.currency_id)
            elif template_rule:
                status_key = "inherited"
                status = _("Inherited")
                price_display = format_amount(self.env, template_rule.fixed_price, pricelist.currency_id)
            else:
                status_key = "not_set"
                status = _("Not Set")
                price_display = False

            rows.append({
                "customer_type": customer_type,
                "customer_type_name": customer_type.display_name,
                "pricelist": pricelist,
                "pricelist_name": pricelist.display_name if pricelist else False,
                "rule": effective_rule,
                "editable_rule": variant_rule,
                "variant_rule": variant_rule,
                "template_rule": template_rule,
                "price_display": price_display,
                "status": status,
                "status_key": status_key,
            })
        return rows

    def _cc_textile_managed_customer_type_price_domain(self, customer_types=False):
        self.ensure_one()
        domain = [
            ("cc_textile_customer_type_price_managed", "=", True),
            ("product_tmpl_id", "=", self.product_tmpl_id.id),
            ("product_id", "=", self.id),
            ("applied_on", "=", "0_product_variant"),
        ]
        if customer_types:
            domain.append(("cc_textile_customer_type_id", "in", customer_types.ids))
        return domain

    def _cc_textile_apply_customer_type_price(self, customer_type, price):
        self.ensure_one()
        ProductPricelistItem = self.env["product.pricelist.item"]
        managed_rules = ProductPricelistItem.search(
            self._cc_textile_managed_customer_type_price_domain(customer_type)
        )

        if price is None:
            managed_rules.unlink()
            return ProductPricelistItem

        pricelist = customer_type.pricelist_id
        if not pricelist:
            raise UserError(_("Customer type '%s' has no pricelist.", customer_type.display_name))

        current_rules = managed_rules.filtered(lambda rule: rule.pricelist_id == pricelist)
        stale_rules = managed_rules - current_rules
        stale_rules.unlink()

        values = {
            "cc_textile_customer_type_id": customer_type.id,
            "cc_textile_customer_type_price_managed": True,
            "pricelist_id": pricelist.id,
            "product_tmpl_id": self.product_tmpl_id.id,
            "product_id": self.id,
            "applied_on": "0_product_variant",
            "display_applied_on": "1_product",
            "compute_price": "fixed",
            "fixed_price": price,
            "min_quantity": 0,
        }
        rule = current_rules[:1]
        duplicate_rules = current_rules - rule
        duplicate_rules.unlink()
        if rule:
            rule.write(values)
            return rule
        return ProductPricelistItem.create(values)
