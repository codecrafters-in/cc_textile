from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

DEFAULT_PRICE_CODE = "ZOTMFVSYEN"


class ResCompany(models.Model):
    _inherit = "res.company"

    cc_textile_label_price_code = fields.Char(
        string="Label Price Code",
        default=DEFAULT_PRICE_CODE,
        help="10 letters: the 1st replaces digit 0, the 2nd digit 1, ... the 10th digit 9. "
             "Used to print coded prices on YH labels.",
    )
    cc_textile_label_title = fields.Char(
        string="Label Title",
        help="Short brand printed at the top of the YH QR labels (e.g. YH). "
             "Empty prints the company name.",
    )
    cc_textile_label_cost_prefix = fields.Char(
        string="Label Cost Prefix",
        default="C",
        help="Printed before the coded cost price on YH labels.",
    )

    @api.constrains("cc_textile_label_price_code")
    def _check_cc_textile_label_price_code(self):
        for company in self:
            code = (company.cc_textile_label_price_code or "").strip().upper()
            if len(code) != 10 or not code.isalpha() or len(set(code)) != 10:
                raise ValidationError(_(
                    "The label price code must be exactly 10 different letters (one per digit 0-9)."
                ))
