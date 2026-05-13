from odoo import fields, models
from odoo.fields import Command


class CcTextileBundle(models.Model):
    _inherit = "cc.textile.bundle"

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


class CcTextileBundleLine(models.Model):
    _inherit = "cc.textile.bundle.line"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_customer_type_ids",
        string="Visible Customer Types",
        readonly=True,
    )
    cc_textile_visibility_country_id = fields.Many2one(
        related="product_tmpl_id.cc_textile_visibility_country_id",
    )
    cc_textile_visible_state_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_state_ids",
        string="Visible States",
        domain="[('country_id', '=', cc_textile_visibility_country_id)]",
        readonly=True,
    )


class CcTextileBundleBuildWizard(models.TransientModel):
    _inherit = "cc.textile.bundle.build.wizard"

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
        help="Leave empty to show this bundle in every state.",
    )

    def _compute_cc_textile_visibility_country_id(self):
        country = self.env["website"]._cc_textile_get_visibility_country()
        for wizard in self:
            wizard.cc_textile_visibility_country_id = country

    def action_create_bundle_product(self):
        action = super().action_create_bundle_product()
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
