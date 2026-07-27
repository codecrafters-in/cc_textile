from odoo import api, models


class ResCompany(models.Model):
    _inherit = "res.company"

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        # A brand-new branch has no company-dependent pricelist stored for any
        # existing customer, so every order raised from it would fall back to the
        # default list. Fill the new company in from each customer's type.
        partners = self.env["res.partner"].sudo().search([
            ("cc_textile_customer_type_id", "!=", False),
        ])
        if partners:
            partners._cc_textile_apply_customer_type_pricelist(companies=companies)
        return companies
