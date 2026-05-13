from odoo import fields, models
from odoo.fields import Command


class CcTextileBundle(models.Model):
    _inherit = "cc.textile.bundle"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_customer_type_ids",
        string="Visible Customer Types",
        readonly=False,
    )


class CcTextileBundleLine(models.Model):
    _inherit = "cc.textile.bundle.line"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        related="product_tmpl_id.cc_textile_visible_customer_type_ids",
        string="Visible Customer Types",
        readonly=True,
    )


class CcTextileBundleBuildWizard(models.TransientModel):
    _inherit = "cc.textile.bundle.build.wizard"

    cc_textile_visible_customer_type_ids = fields.Many2many(
        "cc.textile.customer.type",
        string="Visible Customer Types",
        default=lambda self: self.env["cc.textile.customer.type"].search([("active", "=", True)]),
    )

    def action_create_bundle_product(self):
        action = super().action_create_bundle_product()
        product_template = self.env["product.template"].browse(action.get("res_id")).exists()
        if product_template:
            product_template.write({
                "cc_textile_visible_customer_type_ids": [
                    Command.set(self.cc_textile_visible_customer_type_ids.ids),
                ],
            })
        return action
