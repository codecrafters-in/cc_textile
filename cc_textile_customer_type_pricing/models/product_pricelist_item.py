from odoo import fields, models


class ProductPricelistItem(models.Model):
    _inherit = "product.pricelist.item"

    cc_textile_customer_type_id = fields.Many2one(
        "cc.textile.customer.type",
        string="Textile Customer Type",
        copy=False,
        index=True,
        ondelete="set null",
    )
    cc_textile_customer_type_price_managed = fields.Boolean(
        string="Managed by Textile Customer Type Pricing",
        default=False,
        copy=False,
        index=True,
    )
