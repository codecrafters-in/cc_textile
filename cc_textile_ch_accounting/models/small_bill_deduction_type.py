from odoo import fields, models

CH_GROUP = "cc_textile_ch_accounting.group_ch_accounts"


class SmallBillDeductionType(models.Model):
    _inherit = "cc.textile.small.bill.deduction.type"

    cc_ch_sale_account_id = fields.Many2one(
        "account.account",
        string="CH Account (Customer side)",
        company_dependent=True,
        groups=CH_GROUP,
        help="Debited when this deduction is given to a customer on a CH receipt "
        "(vatav, kasar, discount… are expenses).",
    )
    cc_ch_purchase_account_id = fields.Many2one(
        "account.account",
        string="CH Account (Vendor side)",
        company_dependent=True,
        groups=CH_GROUP,
        help="Credited when this deduction is taken from a vendor on a CH payment "
        "(normally discount / kasar received).",
    )
