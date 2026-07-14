from odoo import fields, models


class CcTextileSmallBillDeductionType(models.Model):
    _name = "cc.textile.small.bill.deduction.type"
    _description = "Small Bill Deduction Type"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
