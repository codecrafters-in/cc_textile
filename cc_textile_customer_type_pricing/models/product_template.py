from markupsafe import Markup, escape

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount


class ProductTemplate(models.Model):
    _inherit = "product.template"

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
                "default_product_tmpl_id": self.id,
            },
        }

    def action_open_cc_textile_variant_customer_type_prices(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Variant Customer Type Prices"),
            "res_model": "cc.textile.variant.customer.type.price.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_product_tmpl_id": self.id,
            },
        }

    def _compute_cc_textile_customer_type_price_summary(self):
        for template in self:
            template.cc_textile_customer_type_price_summary = template._cc_textile_customer_type_price_summary_html()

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
            status_class = "text-success" if row["status_key"] in (
                "variant_price",
                "product_price",
                "pricelist_rule",
            ) else "text-muted"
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
        prices_by_pricelist = self._cc_textile_effective_customer_type_prices(customer_types.pricelist_id)

        rows = []
        for customer_type in customer_types:
            pricelist = customer_type.pricelist_id
            if not pricelist:
                status_key = "missing_pricelist"
                status = _("Missing Pricelist")
                rule = self.env["product.pricelist.item"]
                price = False
                price_display = False
            else:
                price, rule = prices_by_pricelist.get(pricelist.id, (False, self.env["product.pricelist.item"]))
                status_key, status = self._cc_textile_customer_type_price_status(rule)
                price_display = format_amount(self.env, price, pricelist.currency_id)

            rows.append({
                "customer_type": customer_type,
                "customer_type_name": customer_type.display_name,
                "pricelist": pricelist,
                "pricelist_name": pricelist.display_name if pricelist else False,
                "rule": rule,
                "editable_rule": rule,
                "price_value": price,
                "price_display": price_display,
                "status": status,
                "status_key": status_key,
            })
        return rows

    def _cc_textile_effective_customer_type_prices(self, pricelists):
        self.ensure_one()
        if not pricelists:
            return {}

        price_data = pricelists._compute_price_rule_multi(self, 1.0).get(self.id, {})
        rule_ids = [
            rule_id
            for price, rule_id in price_data.values()
            if rule_id
        ]
        rules_by_id = {
            rule.id: rule
            for rule in self.env["product.pricelist.item"].browse(rule_ids)
        }
        return {
            pricelist.id: (
                price_data[pricelist.id][0],
                rules_by_id.get(price_data[pricelist.id][1], self.env["product.pricelist.item"]),
            )
            for pricelist in pricelists
            if pricelist.id in price_data
        }

    def _cc_textile_customer_type_price_status(self, rule):
        self.ensure_one()
        if not rule:
            return "base_price", _("Base Price")
        if rule.applied_on == "0_product_variant":
            return "variant_price", _("Variant Price")
        if rule.applied_on == "1_product":
            return "product_price", _("Product Price")
        return "pricelist_rule", _("Pricelist Rule")

    def _cc_textile_managed_customer_type_price_domain(self, customer_types=False):
        self.ensure_one()
        domain = [
            ("cc_textile_customer_type_price_managed", "=", True),
            ("product_tmpl_id", "=", self.id),
            ("product_id", "=", False),
            ("applied_on", "=", "1_product"),
        ]
        if customer_types:
            domain.append(("cc_textile_customer_type_id", "in", customer_types.ids))
        return domain

    def _cc_textile_exact_customer_type_price_domain(self, pricelist):
        self.ensure_one()
        return [
            ("pricelist_id", "=", pricelist.id),
            ("product_tmpl_id", "=", self.id),
            ("product_id", "=", False),
            ("applied_on", "=", "1_product"),
        ]

    def _cc_textile_is_exact_customer_type_price_rule(self, rule):
        self.ensure_one()
        return bool(
            rule
            and rule.applied_on == "1_product"
            and rule.product_tmpl_id == self
            and not rule.product_id
        )

    def _cc_textile_apply_customer_type_price(self, customer_type, price, applied_rule=False):
        self.ensure_one()
        ProductPricelistItem = self.env["product.pricelist.item"]
        pricelist = customer_type.pricelist_id
        if price is not None and not pricelist:
            raise UserError(_("Customer type '%s' has no pricelist.", customer_type.display_name))
        if not pricelist:
            return ProductPricelistItem

        exact_domain = self._cc_textile_exact_customer_type_price_domain(pricelist)
        exact_rules = ProductPricelistItem.search(exact_domain)
        managed_rules = exact_rules.filtered("cc_textile_customer_type_price_managed")

        if price is None:
            managed_rules.unlink()
            return ProductPricelistItem

        rule = ProductPricelistItem
        if self._cc_textile_is_exact_customer_type_price_rule(applied_rule):
            rule = applied_rule
        elif exact_rules:
            rule = exact_rules[:1]

        stale_rules = managed_rules - rule
        stale_rules.unlink()

        values = {
            "cc_textile_customer_type_id": customer_type.id,
            "cc_textile_customer_type_price_managed": True,
            "pricelist_id": pricelist.id,
            "product_tmpl_id": self.id,
            "product_id": False,
            "applied_on": "1_product",
            "display_applied_on": "1_product",
            "compute_price": "fixed",
            "fixed_price": price,
            "min_quantity": 0,
        }
        duplicate_rules = exact_rules - rule
        duplicate_rules = duplicate_rules.filtered("cc_textile_customer_type_price_managed")
        duplicate_rules.unlink()
        if rule:
            rule.write(values)
            return rule
        return ProductPricelistItem.create(values)
