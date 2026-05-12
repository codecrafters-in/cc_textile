from odoo import fields, models


class CCTextileCustomerType(models.Model):
    _name = "cc.textile.customer.type"
    _description = "Textile Customer Type"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(copy=False)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    pricelist_id = fields.Many2one(
        "product.pricelist",
        string="Pricelist",
        domain=lambda self: [("company_id", "in", (self.env.company.id, False))],
        help="Applied to the contact when this customer type is selected or approved.",
    )

    _code_uniq = models.Constraint("UNIQUE(code)", "Customer type code must be unique.")
