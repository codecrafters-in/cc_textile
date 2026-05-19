from odoo import fields, models


class WebsiteOrderRejectReason(models.Model):
    _name = "cc.textile.website.order.reject.reason"
    _description = "Website Order Rejection Reason"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
