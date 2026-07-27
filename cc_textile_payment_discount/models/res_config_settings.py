from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_discount_account_id = fields.Many2one(
        related="company_id.cc_discount_account_id",
        readonly=False,
        string="Customer Discount / Kasar Account",
    )
    cc_vendor_discount_account_id = fields.Many2one(
        related="company_id.cc_vendor_discount_account_id",
        readonly=False,
        string="Vendor Discount / Kasar Account",
    )
