from odoo import fields, models
from odoo.fields import Command


class CcTextileSet(models.Model):
    _inherit = "cc.textile.set"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_customer_type_ids",
        string="Visible Customer Types",
        readonly=False,
    )
    cc_textile_visibility_country_id = fields.Many2one(
        related="product_tmpl_id.cc_textile_visibility_country_id",
    )
    cc_textile_visible_state_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_state_ids",
        string="Visible States",
        domain="[('country_id', '=', cc_textile_visibility_country_id)]",
        readonly=False,
    )

    def _cc_textile_get_website_selector_data(self):
        data = super()._cc_textile_get_website_selector_data()
        if self.env["website"]._cc_textile_get_current_customer_type() is None:
            return data

        visible_option_ids = set(
            self.option_ids.filtered(
                lambda option: option.product_tmpl_id._cc_textile_is_visible_for_current_website_customer()
            ).ids
        )
        data["options"] = [
            option_data
            for option_data in data["options"]
            if option_data["id"] in visible_option_ids
        ]

        used_value_ids_by_attribute = {attribute["id"]: set() for attribute in data["attributes"]}
        for option_data in data["options"]:
            for attribute_id, value_id in option_data["key"].items():
                used_value_ids_by_attribute.setdefault(int(attribute_id), set()).add(int(value_id))

        attributes = []
        for attribute in data["attributes"]:
            value_ids = used_value_ids_by_attribute.get(attribute["id"], set())
            values = [
                value
                for value in attribute["values"]
                if value["id"] in value_ids
            ]
            if values:
                attributes.append({**attribute, "values": values})
        data["attributes"] = attributes
        return data


class CcTextileSetOption(models.Model):
    _inherit = "cc.textile.set.option"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_customer_type_ids",
        string="Visible Customer Types",
        readonly=False,
    )
    cc_textile_visibility_country_id = fields.Many2one(
        related="product_tmpl_id.cc_textile_visibility_country_id",
    )
    cc_textile_visible_state_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_state_ids",
        string="Visible States",
        domain="[('country_id', '=', cc_textile_visibility_country_id)]",
        readonly=False,
    )


class CcTextileSetBuildWizard(models.TransientModel):
    _inherit = "cc.textile.set.build.wizard"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        "cc.textile.customer.type",
        string="Visible Customer Types",
        default=lambda self: self.env["cc.textile.customer.type"].search([("active", "=", True)]),
    )
    cc_textile_visibility_country_id = fields.Many2one(
        "res.country",
        string="Textile Visibility Country",
        compute="_compute_cc_textile_visibility_country_id",
    )
    cc_textile_visible_state_ids = fields.Many2many(
        "res.country.state",
        string="Visible States",
        domain="[('country_id', '=', cc_textile_visibility_country_id)]",
        help="Leave empty to show this set in every state.",
    )

    def _compute_cc_textile_visibility_country_id(self):
        country = self.env["website"]._cc_textile_get_visibility_country()
        for wizard in self:
            wizard.cc_textile_visibility_country_id = country

    def action_create_set_product(self):
        action = super().action_create_set_product()
        product_template = self.env["product.template"].browse(action.get("res_id")).exists()
        if product_template:
            product_template.write({
                "cc_textile_visible_customer_type_ids": [
                    Command.set(self.cc_textile_visible_customer_type_ids.ids),
                ],
                "cc_textile_visible_state_ids": [
                    Command.set(self.cc_textile_visible_state_ids.ids),
                ],
            })
        return action

    def _create_option_product_and_bom(self, textile_set, option):
        option_record, kit_product = super()._create_option_product_and_bom(textile_set, option)
        option_record.product_tmpl_id.write({
            "cc_textile_visible_customer_type_ids": [
                Command.set(self.cc_textile_visible_customer_type_ids.ids),
            ],
            "cc_textile_visible_state_ids": [
                Command.set(self.cc_textile_visible_state_ids.ids),
            ],
        })
        return option_record, kit_product
