from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tools import float_compare, float_repr


class CCTextileCustomerTypePriceWizard(models.TransientModel):
    _name = "cc.textile.customer.type.price.wizard"
    _description = "Textile Customer Type Price Wizard"

    product_tmpl_id = fields.Many2one(
        "product.template",
        string="Product",
        required=True,
        readonly=True,
    )
    product_id = fields.Many2one(
        "product.product",
        string="Variant",
        readonly=True,
    )
    line_ids = fields.One2many(
        "cc.textile.customer.type.price.wizard.line",
        "wizard_id",
        string="Customer Type Prices",
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        product_id = values.get("product_id") or self.env.context.get("default_product_id")
        product_variant = self.env["product.product"].browse(product_id).exists()
        product_tmpl_id = values.get("product_tmpl_id") or self.env.context.get("default_product_tmpl_id")
        product_template = self.env["product.template"].browse(product_tmpl_id).exists()
        price_target = product_variant or product_template
        if price_target:
            if product_variant:
                values["product_id"] = product_variant.id
                values["product_tmpl_id"] = product_variant.product_tmpl_id.id
            else:
                values["product_tmpl_id"] = product_template.id
            if "line_ids" in fields_list:
                values["line_ids"] = [
                    Command.create(line_values)
                    for line_values in self._prepare_customer_type_price_lines(price_target)
                ]
        return values

    def action_apply(self):
        self.ensure_one()
        price_target = self.product_id or self.product_tmpl_id
        for line in self.line_ids:
            price = line._cc_textile_parse_price()
            if price is None:
                if (
                    line.applied_rule_id.cc_textile_customer_type_price_managed
                    and price_target._cc_textile_is_exact_customer_type_price_rule(line.applied_rule_id)
                ):
                    price_target._cc_textile_apply_customer_type_price(
                        line.customer_type_id,
                        None,
                        applied_rule=line.applied_rule_id,
                    )
                continue
            if not line.pricelist_id:
                raise UserError(
                    _("Set a pricelist on customer type '%s' before entering a price.", line.customer_type_id.display_name)
                )
            if line._cc_textile_is_price_unchanged(price):
                continue
            price_target._cc_textile_apply_customer_type_price(
                line.customer_type_id,
                price,
                applied_rule=line.applied_rule_id,
            )
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def _prepare_customer_type_price_lines(self, product):
        customer_types = self.env["cc.textile.customer.type"].search([("active", "=", True)])
        rows = product._cc_textile_customer_type_price_rows()
        rows_by_customer_type = {
            row["customer_type"].id: row
            for row in rows
        }

        line_values = []
        for customer_type in customer_types:
            row = rows_by_customer_type.get(customer_type.id, {})
            rule = row.get("rule")
            price = row.get("price_value")
            has_price = price is not False and price is not None
            pricelist = customer_type.pricelist_id
            line_values.append({
                "sequence": customer_type.sequence,
                "customer_type_id": customer_type.id,
                "pricelist_id": pricelist.id,
                "currency_id": pricelist.currency_id.id,
                "price_input": self._format_price_input(price, pricelist.currency_id) if pricelist and has_price else False,
                "has_initial_price": has_price,
                "initial_price": price if has_price else 0.0,
                "applied_rule_id": rule.id,
                "price_source": row.get("status_key") or "base_price",
                "status": row.get("status") or _("Not Set"),
            })
        return line_values

    def _format_price_input(self, price, currency):
        precision = currency.decimal_places if currency else 2
        return float_repr(price, precision_digits=precision)


class CCTextileCustomerTypePriceWizardLine(models.TransientModel):
    _name = "cc.textile.customer.type.price.wizard.line"
    _description = "Textile Customer Type Price Wizard Line"
    _order = "sequence, id"

    wizard_id = fields.Many2one(
        "cc.textile.customer.type.price.wizard",
        required=True,
        ondelete="cascade",
    )
    sequence = fields.Integer(default=10)
    customer_type_id = fields.Many2one(
        "cc.textile.customer.type",
        string="Customer Type",
        required=True,
        readonly=True,
    )
    pricelist_id = fields.Many2one(
        "product.pricelist",
        string="Pricelist",
        readonly=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        readonly=True,
    )
    applied_rule_id = fields.Many2one(
        "product.pricelist.item",
        readonly=True,
    )
    has_initial_price = fields.Boolean(readonly=True)
    initial_price = fields.Float(readonly=True)
    price_source = fields.Selection(
        selection=[
            ("variant_price", "Variant Price"),
            ("product_price", "Product Price"),
            ("pricelist_rule", "Pricelist Rule"),
            ("base_price", "Base Price"),
            ("missing_pricelist", "Missing Pricelist"),
        ],
        readonly=True,
    )
    price_input = fields.Char(
        string="Price",
        help="Leave empty to remove the customer-type price for this product.",
    )
    status = fields.Char(readonly=True)

    def _cc_textile_parse_price(self):
        self.ensure_one()
        value = (self.price_input or "").strip()
        if not value:
            return None
        normalized_value = value.replace(",", "")
        try:
            price = float(normalized_value)
        except ValueError as error:
            raise UserError(
                _("Enter a valid price for customer type '%s'.", self.customer_type_id.display_name)
            ) from error
        if price < 0:
            raise UserError(_("Price cannot be negative for customer type '%s'.", self.customer_type_id.display_name))
        return price

    def _cc_textile_is_price_unchanged(self, price):
        self.ensure_one()
        if not self.has_initial_price:
            return False
        precision_digits = self.currency_id.decimal_places if self.currency_id else 2
        return float_compare(price, self.initial_price, precision_digits=precision_digits) == 0
