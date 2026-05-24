from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_repr


class CCTextileSetOptionCustomerTypePriceWizard(models.TransientModel):
    _name = "cc.textile.set.option.customer.type.price.wizard"
    _description = "Textile Set Option Customer Type Price Wizard"

    set_id = fields.Many2one(
        "cc.textile.set",
        string="Textile Set",
        required=True,
        readonly=True,
    )
    matrix_data = fields.Json(
        string="Set Option Customer Type Prices",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        set_id = values.get("set_id") or self.env.context.get("default_set_id")
        textile_set = self.env["cc.textile.set"].browse(set_id).exists()
        if textile_set:
            values["set_id"] = textile_set.id
            if "matrix_data" in fields_list:
                values["matrix_data"] = textile_set._cc_textile_prepare_option_price_matrix()
        return values

    def action_apply(self):
        self.ensure_one()
        if not self.set_id:
            return {"type": "ir.actions.client", "tag": "soft_reload"}

        SetOption = self.env["cc.textile.set.option"]
        CustomerType = self.env["cc.textile.customer.type"]
        Rule = self.env["product.pricelist.item"]
        matrix = self.matrix_data or {}
        columns_by_id = {
            column.get("customer_type_id"): column
            for column in matrix.get("columns", [])
            if column.get("customer_type_id")
        }

        for row in matrix.get("rows", []):
            option = SetOption.browse(row.get("option_id")).exists()
            if not option or option.set_id != self.set_id:
                continue
            for customer_type_id, cell in (row.get("cells") or {}).items():
                customer_type = CustomerType.browse(int(customer_type_id)).exists()
                if not customer_type:
                    continue
                column = columns_by_id.get(customer_type.id, {})
                if column.get("missing_pricelist"):
                    continue

                price = self._parse_matrix_price(option, customer_type, cell.get("price_input"))
                applied_rule = Rule.browse(cell.get("applied_rule_id")).exists()
                target = option._cc_textile_option_price_rule_target(applied_rule)
                if price is None:
                    if (
                        applied_rule.cc_textile_customer_type_price_managed
                        and option._cc_textile_is_exact_option_price_rule(applied_rule)
                    ):
                        target._cc_textile_apply_customer_type_price(
                            customer_type,
                            None,
                            applied_rule=applied_rule,
                        )
                    continue
                if self._is_matrix_price_unchanged(price, customer_type, cell):
                    continue
                target._cc_textile_apply_customer_type_price(
                    customer_type,
                    price,
                    applied_rule=applied_rule,
                )
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def _parse_matrix_price(self, option, customer_type, price_input):
        value = (price_input or "").strip()
        if not value:
            return None
        normalized_value = value.replace(",", "")
        try:
            price = float(normalized_value)
        except ValueError as error:
            raise UserError(
                _(
                    "Enter a valid price for %(option)s / %(customer_type)s.",
                    option=option.display_name,
                    customer_type=customer_type.display_name,
                )
            ) from error
        if price < 0:
            raise UserError(
                _(
                    "Price cannot be negative for %(option)s / %(customer_type)s.",
                    option=option.display_name,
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

    def _format_price_input(self, price, currency):
        precision = currency.decimal_places if currency else 2
        return float_repr(price, precision_digits=precision)
