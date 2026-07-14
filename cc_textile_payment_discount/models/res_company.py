from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cc_discount_account_id = fields.Many2one(
        "account.account",
        string="Customer Discount / Kasar Account",
        domain="[('account_type', 'not in', ('asset_receivable', 'liability_payable')), ('active', '=', True)]",
        help="Default account used to book customer discounts / kasar given while "
        "registering an invoice payment.",
    )
