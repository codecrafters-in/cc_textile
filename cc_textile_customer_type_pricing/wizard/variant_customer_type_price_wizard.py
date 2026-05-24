from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_repr


class CCTextileVariantCustomerTypePriceWizard(models.TransientModel):
    _name = "cc.textile.variant.customer.type.price.wizard"
    _description = "Textile Variant Customer Type Price Wizard"

    product_tmpl_id = fields.Many2one(
        "product.template",
        string="Product",
        required=True,
        readonly=True,
    )
    matrix_data = fields.Json(
        string="Variant Customer Type Prices",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        product_tmpl_id = values.get("product_tmpl_id") or self.env.context.get("default_product_tmpl_id")
        product_template = self.env["product.template"].browse(product_tmpl_id).exists()
        if product_template:
            values["product_tmpl_id"] = product_template.id
            if "matrix_data" in fields_list:
                values["matrix_data"] = self._prepare_matrix_data(product_template)
        return values

    def action_apply(self):
        self.ensure_one()
        if not self.product_tmpl_id:
            return {"type": "ir.actions.client", "tag": "soft_reload"}

        Product = self.env["product.product"]
        CustomerType = self.env["cc.textile.customer.type"]
        Rule = self.env["product.pricelist.item"]
        matrix = self.matrix_data or {}
        columns_by_id = {
            column.get("customer_type_id"): column
            for column in matrix.get("columns", [])
            if column.get("customer_type_id")
        }

        for row in matrix.get("rows", []):
            product = Product.browse(row.get("product_id")).exists()
            if not product or product.product_tmpl_id != self.product_tmpl_id:
                continue
            for customer_type_id, cell in (row.get("cells") or {}).items():
                customer_type = CustomerType.browse(int(customer_type_id)).exists()
                if not customer_type:
                    continue
                column = columns_by_id.get(customer_type.id, {})
                if column.get("missing_pricelist"):
                    continue

                price = self._parse_matrix_price(product, customer_type, cell.get("price_input"))
                applied_rule = Rule.browse(cell.get("applied_rule_id")).exists()
                if price is None:
                    if (
                        applied_rule.cc_textile_customer_type_price_managed
                        and product._cc_textile_is_exact_customer_type_price_rule(applied_rule)
                    ):
                        product._cc_textile_apply_customer_type_price(
                            customer_type,
                            None,
                            applied_rule=applied_rule,
                        )
                    continue
                if self._is_matrix_price_unchanged(price, customer_type, cell):
                    continue
                product._cc_textile_apply_customer_type_price(
                    customer_type,
                    price,
                    applied_rule=applied_rule,
                )
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def _prepare_matrix_data(self, product_template):
        customer_types = self.env["cc.textile.customer.type"].search([("active", "=", True)])
        products = product_template.product_variant_ids.filtered("active").sorted(
            lambda product: (product.default_code or "", product.display_name, product.id)
        )
        pricelists = customer_types.pricelist_id
        prices_by_product = {}
        rules_by_id = {}
        if products and pricelists:
            prices_by_product = pricelists._compute_price_rule_multi(products, 1.0)
            rule_ids = {
                rule_id
                for product_prices in prices_by_product.values()
                for price, rule_id in product_prices.values()
                if rule_id
            }
            rules_by_id = {
                rule.id: rule
                for rule in self.env["product.pricelist.item"].browse(rule_ids)
            }

        columns = self._prepare_matrix_columns(customer_types)
        rows = []
        for product in products:
            product_prices = prices_by_product.get(product.id, {})
            cells = {}
            for customer_type in customer_types:
                cells[str(customer_type.id)] = self._prepare_matrix_cell(
                    product,
                    customer_type,
                    product_prices,
                    rules_by_id,
                )
            rows.append({
                "product_id": product.id,
                "product_name": product.display_name,
                "default_code": product.default_code or "",
                "cells": cells,
            })

        return {
            "columns": columns,
            "rows": rows,
            "has_customer_types": bool(customer_types),
            "has_variants": bool(products),
            "empty_message": _("Create customer types and active product variants to configure variant prices."),
        }

    def _prepare_matrix_columns(self, customer_types):
        columns = []
        for customer_type in customer_types:
            pricelist = customer_type.pricelist_id
            columns.append({
                "customer_type_id": customer_type.id,
                "name": customer_type.display_name,
                "pricelist_id": pricelist.id,
                "pricelist_name": pricelist.display_name if pricelist else _("Missing Pricelist"),
                "missing_pricelist": not bool(pricelist),
            })
        return columns

    def _prepare_matrix_cell(self, product, customer_type, product_prices, rules_by_id):
        pricelist = customer_type.pricelist_id
        if not pricelist:
            return {
                "price_input": "",
                "initial_price_input": "",
                "has_initial_price": False,
                "initial_price": 0.0,
                "applied_rule_id": False,
                "status": _("Missing Pricelist"),
                "status_key": "missing_pricelist",
                "readonly": True,
            }

        price, rule_id = product_prices.get(pricelist.id, (False, False))
        rule = rules_by_id.get(rule_id, self.env["product.pricelist.item"])
        status_key, status = product._cc_textile_customer_type_price_status(rule)
        has_price = price is not False and price is not None
        price_input = self._format_price_input(price, pricelist.currency_id) if has_price else ""
        return {
            "price_input": price_input,
            "initial_price_input": price_input,
            "has_initial_price": has_price,
            "initial_price": price if has_price else 0.0,
            "applied_rule_id": rule.id,
            "status": status,
            "status_key": status_key,
            "readonly": False,
        }

    def _format_price_input(self, price, currency):
        precision = currency.decimal_places if currency else 2
        return float_repr(price, precision_digits=precision)

    def _parse_matrix_price(self, product, customer_type, price_input):
        value = (price_input or "").strip()
        if not value:
            return None
        normalized_value = value.replace(",", "")
        try:
            price = float(normalized_value)
        except ValueError as error:
            raise UserError(
                _(
                    "Enter a valid price for %(product)s / %(customer_type)s.",
                    product=product.display_name,
                    customer_type=customer_type.display_name,
                )
            ) from error
        if price < 0:
            raise UserError(
                _(
                    "Price cannot be negative for %(product)s / %(customer_type)s.",
                    product=product.display_name,
                    customer_type=customer_type.display_name,
                )
            )
        return price

    def _is_matrix_price_unchanged(self, price, customer_type, cell):
        if not cell.get("has_initial_price"):
            return False
        currency = customer_type.pricelist_id.currency_id
        precision_digits = currency.decimal_places if currency else 2
        return float_compare(price, cell.get("initial_price") or 0.0, precision_digits=precision_digits) == 0
