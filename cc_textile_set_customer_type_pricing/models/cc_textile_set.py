from markupsafe import Markup, escape

from odoo import _, fields, models
from odoo.http import request
from odoo.tools import format_amount, float_repr


class CCTextileSet(models.Model):
    _inherit = "cc.textile.set"

    cc_textile_customer_type_price_summary = fields.Html(
        string="Customer Type Prices",
        compute="_compute_cc_textile_customer_type_price_summary",
        sanitize=False,
    )
    cc_textile_option_customer_type_price_summary = fields.Html(
        string="Set Option Customer Type Prices",
        compute="_compute_cc_textile_option_customer_type_price_summary",
        sanitize=False,
    )

    def action_open_cc_textile_customer_type_prices(self):
        self.ensure_one()
        price_target = self._cc_textile_customer_type_price_target()
        return price_target.action_open_cc_textile_customer_type_prices() if price_target else False

    def action_open_cc_textile_option_customer_type_prices(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Set Option Customer Type Prices"),
            "res_model": "cc.textile.set.option.customer.type.price.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_set_id": self.id,
            },
        }

    def _cc_textile_get_website_selector_data(self):
        self.ensure_one()
        data = super()._cc_textile_get_website_selector_data()
        website, sale_order = self._cc_textile_get_stock_context()
        pricelist = self._cc_textile_get_website_pricelist(website, sale_order)
        if not pricelist:
            return data

        options_by_id = {
            option.id: option
            for option in self.sudo().option_ids
            if option.product_id and option.combo_item_id
        }
        price_data = self.sudo()._cc_textile_get_option_price_data(
            self.sudo().option_ids.filtered(lambda option: option.id in options_by_id),
            pricelist,
        )
        set_price = price_data.get("set_prices", {}).get(pricelist.id, (self.list_price, False))[0] or 0.0
        for option_data in data.get("options", []):
            option = options_by_id.get(option_data.get("id"))
            if not option:
                continue
            final_price, rule = option._cc_textile_get_effective_final_price(pricelist, price_data)
            option_data["final_price"] = final_price
            option_data["extra_price"] = final_price - set_price if rule else option_data.get("extra_price", 0.0)
            option_data["price_status"] = "option_price" if rule else "inherited_set_price"
        return data

    def _compute_cc_textile_customer_type_price_summary(self):
        for textile_set in self:
            price_target = textile_set._cc_textile_customer_type_price_target()
            if price_target:
                textile_set.cc_textile_customer_type_price_summary = (
                    price_target._cc_textile_customer_type_price_summary_html()
                )
            else:
                textile_set.cc_textile_customer_type_price_summary = Markup(
                    "<div class='text-muted'>%s</div>"
                ) % escape(_("Create the set product before configuring customer type prices."))

    def _compute_cc_textile_option_customer_type_price_summary(self):
        for textile_set in self:
            textile_set.cc_textile_option_customer_type_price_summary = (
                textile_set._cc_textile_option_customer_type_price_summary_html()
            )

    def _cc_textile_customer_type_price_target(self):
        self.ensure_one()
        return self.product_tmpl_id

    def _cc_textile_option_customer_type_price_summary_html(self):
        self.ensure_one()
        matrix = self._cc_textile_prepare_option_price_matrix()
        if not matrix.get("rows"):
            return Markup(
                "<div class='text-muted'>%s</div>"
            ) % escape(matrix.get("empty_message") or _("Create set options to configure option prices."))

        header = Markup("<th>%s</th>") % escape(_("Set Option"))
        for column in matrix.get("columns", []):
            header += Markup("<th class='text-end'>%s</th>") % escape(column.get("name") or "")

        body = Markup("")
        for row in matrix.get("rows", []):
            row_html = Markup("<td>%s</td>") % escape(row.get("product_name") or "")
            for column in matrix.get("columns", []):
                cell = (row.get("cells") or {}).get(str(column.get("customer_type_id"))) or {}
                price = cell.get("price")
                if price is False or price is None:
                    price_display = Markup("<span class='text-muted'>%s</span>") % escape("--")
                else:
                    currency = self.env["res.currency"].browse(column.get("currency_id"))
                    price_display = format_amount(self.env, price, currency)
                status_class = "text-success" if cell.get("status_key") == "option_price" else "text-muted"
                if cell.get("status_key") == "missing_pricelist":
                    status_class = "text-danger"
                row_html += Markup(
                    "<td class='text-end'>%s<div class='small %s'>%s</div></td>"
                ) % (
                    price_display,
                    escape(status_class),
                    escape(cell.get("status") or ""),
                )
            body += Markup("<tr>%s</tr>") % row_html

        return Markup(
            """
            <div class="o_cc_textile_customer_type_price_summary mt-3">
                <div class="fw-semibold mb-2">%s</div>
                <table class="table table-sm table-hover mb-0">
                    <thead><tr>%s</tr></thead>
                    <tbody>%s</tbody>
                </table>
            </div>
            """
        ) % (
            escape(_("Set Option Prices")),
            header,
            body,
        )

    def _cc_textile_prepare_option_price_matrix(self):
        self.ensure_one()
        customer_types = self.env["cc.textile.customer.type"].search([("active", "=", True)])
        options = self.option_ids.filtered(lambda option: option.product_id and option.combo_item_id).sorted(
            lambda option: (option.sequence, option.name or "", option.id)
        )
        columns = self._cc_textile_prepare_option_price_columns(customer_types)
        price_data = self._cc_textile_get_option_price_data(options, customer_types.pricelist_id)

        rows = []
        for option in options:
            cells = {}
            for customer_type in customer_types:
                cells[str(customer_type.id)] = option._cc_textile_prepare_customer_type_option_price_cell(
                    customer_type,
                    price_data,
                )
            rows.append({
                "option_id": option.id,
                "product_id": option.product_id.id,
                "product_name": option.display_name,
                "default_code": option.product_id.default_code or option.product_tmpl_id.display_name or "",
                "cells": cells,
            })

        return {
            "row_header_label": _("Set Option"),
            "columns": columns,
            "rows": rows,
            "has_customer_types": bool(customer_types),
            "has_variants": bool(options),
            "empty_message": _("Create customer types and set options to configure option prices."),
        }

    def _cc_textile_prepare_option_price_columns(self, customer_types):
        columns = []
        for customer_type in customer_types:
            pricelist = customer_type.pricelist_id
            columns.append({
                "customer_type_id": customer_type.id,
                "name": customer_type.display_name,
                "pricelist_id": pricelist.id,
                "pricelist_name": pricelist.display_name if pricelist else _("Missing Pricelist"),
                "currency_id": pricelist.currency_id.id if pricelist else False,
                "missing_pricelist": not bool(pricelist),
            })
        return columns

    def _cc_textile_get_option_price_data(self, options, pricelists):
        self.ensure_one()
        price_data = {
            "option_prices": {},
            "set_prices": {},
            "rules_by_id": {},
        }
        if not pricelists:
            return price_data
        products = options.mapped("product_id")
        if products:
            price_data["option_prices"] = pricelists._compute_price_rule_multi(products, 1.0)
        if self.product_tmpl_id:
            price_data["set_prices"] = pricelists._compute_price_rule_multi(self.product_tmpl_id, 1.0).get(
                self.product_tmpl_id.id,
                {},
            )
        rule_ids = {
            rule_id
            for product_prices in price_data["option_prices"].values()
            for price, rule_id in product_prices.values()
            if rule_id
        }
        rule_ids |= {
            rule_id
            for price, rule_id in price_data["set_prices"].values()
            if rule_id
        }
        price_data["rules_by_id"] = {
            rule.id: rule
            for rule in self.env["product.pricelist.item"].browse(rule_ids)
        }
        return price_data

    def _cc_textile_get_website_pricelist(self, website, sale_order):
        # Tablet context: use the order's pricelist (customer's configured pricelist),
        # same as standard Odoo sale order behaviour.
        tablet_pricelist_id = self.env.context.get("cc_textile_tablet_pricelist_id")
        if tablet_pricelist_id:
            return self.env["product.pricelist"].browse(tablet_pricelist_id).exists()

        pricelist = sale_order.pricelist_id if sale_order else self.env["product.pricelist"]
        try:
            if not pricelist and request and getattr(request, "pricelist", False):
                pricelist = request.pricelist
            if not pricelist and website and request:
                pricelist = website._get_and_cache_current_pricelist()
        except RuntimeError:
            pass
        return pricelist


class CCTextileSetOption(models.Model):
    _inherit = "cc.textile.set.option"

    def _cc_textile_is_exact_option_price_rule(self, rule):
        self.ensure_one()
        return bool(
            rule
            and (
                (
                    rule.applied_on == "0_product_variant"
                    and rule.product_id == self.product_id
                )
                or (
                    rule.applied_on == "1_product"
                    and rule.product_tmpl_id == self.product_tmpl_id
                    and not rule.product_id
                )
            )
        )

    def _cc_textile_option_price_rule_target(self, rule=False):
        self.ensure_one()
        if rule and rule.applied_on == "0_product_variant" and rule.product_id == self.product_id:
            return self.product_id
        return self.product_tmpl_id

    def _cc_textile_prepare_customer_type_option_price_cell(self, customer_type, price_data):
        self.ensure_one()
        pricelist = customer_type.pricelist_id
        if not pricelist:
            return {
                "price": False,
                "price_input": "",
                "initial_price_input": "",
                "has_initial_price": False,
                "initial_price": 0.0,
                "applied_rule_id": False,
                "status": _("Missing Pricelist"),
                "status_key": "missing_pricelist",
                "readonly": True,
            }

        price, rule = self._cc_textile_get_effective_final_price(pricelist, price_data)
        precision = pricelist.currency_id.decimal_places
        price_input = float_repr(price, precision_digits=precision) if price is not False else ""
        return {
            "price": price,
            "price_input": price_input,
            "initial_price_input": price_input,
            "has_initial_price": price is not False,
            "initial_price": price if price is not False else 0.0,
            "applied_rule_id": rule.id,
            "status": _("Option Price") if rule else _("Inherited Set Price"),
            "status_key": "option_price" if rule else "inherited_set_price",
            "readonly": False,
        }

    def _cc_textile_get_effective_final_price(self, pricelist, price_data=False):
        self.ensure_one()
        price_data = price_data or self.set_id._cc_textile_get_option_price_data(self, pricelist)
        rules_by_id = price_data.get("rules_by_id", {})
        product_prices = price_data.get("option_prices", {}).get(self.product_id.id, {})
        option_price, option_rule_id = product_prices.get(pricelist.id, (False, False))
        option_rule = rules_by_id.get(option_rule_id, self.env["product.pricelist.item"])
        if self._cc_textile_is_exact_option_price_rule(option_rule):
            return option_price, option_rule

        set_price, _set_rule_id = price_data.get("set_prices", {}).get(pricelist.id, (self.set_id.list_price, False))
        return (set_price or 0.0) + (self.combo_item_id.extra_price or 0.0), self.env["product.pricelist.item"]
