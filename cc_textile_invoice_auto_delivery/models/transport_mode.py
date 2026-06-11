from odoo import fields, models


class CcTextileTransportMode(models.Model):
    _name = "cc.textile.transport.mode"
    _description = "Transport Mode"
    _order = "name"

    name = fields.Char(required=True)

    _name_uniq = models.Constraint("UNIQUE(name)", "This transport mode already exists.")
