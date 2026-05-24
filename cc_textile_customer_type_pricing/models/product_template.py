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
            status_class = "text-success" if row["status_key"] == "set" else "text-muted"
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
        managed_rules = self.env["product.pricelist.item"].search(
            self._cc_textile_managed_customer_type_price_domain(customer_types)
        )
        rules_by_key = {}
        for rule in managed_rules.sorted(lambda item: item.id, reverse=True):
            rules_by_key.setdefault((rule.cc_textile_customer_type_id.id, rule.pricelist_id.id), rule)

        rows = []
        for customer_type in customer_types:
            pricelist = customer_type.pricelist_id
            rule = rules_by_key.get((customer_type.id, pricelist.id)) if pricelist else False
            if not pricelist:
                status_key = "missing_pricelist"
                status = _("Missing Pricelist")
                price_display = False
            elif rule:
                status_key = "set"
                status = _("Set")
                price_display = format_amount(self.env, rule.fixed_price, pricelist.currency_id)
            else:
                status_key = "not_set"
                status = _("Not Set")
                price_display = False

            rows.append({
                "customer_type": customer_type,
                "customer_type_name": customer_type.display_name,
                "pricelist": pricelist,
                "pricelist_name": pricelist.display_name if pricelist else False,
                "rule": rule,
                "editable_rule": rule,
                "price_display": price_display,
                "status": status,
                "status_key": status_key,
            })
        return rows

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
            "product_tmpl_id": self.id,
            "product_id": False,
            "applied_on": "1_product",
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
