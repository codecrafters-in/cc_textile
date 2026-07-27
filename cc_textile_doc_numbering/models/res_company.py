import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

DOC_CODE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*$")


class ResCompany(models.Model):
    _inherit = "res.company"

    cc_doc_code = fields.Char(
        string="Document Code",
        copy=False,
        help="Short code placed in front of this company's document numbers, "
        "e.g. ACR gives ACR/INV/0001. Letters and digits only.",
    )

    @api.constrains("cc_doc_code")
    def _check_cc_doc_code(self):
        for company in self:
            code = company.cc_doc_code
            if not code:
                continue
            if not DOC_CODE_RE.match(code):
                raise ValidationError(
                    _(
                        "Document code %s must start with a letter and contain only letters "
                        "and digits -- no spaces or separators.",
                        code,
                    )
                )
            if len(code) > 6:
                raise ValidationError(
                    _("Document code %s is too long; keep it to 6 characters or fewer.", code)
                )
            duplicate = self.sudo().search(
                [("id", "!=", company.id), ("cc_doc_code", "=ilike", code)], limit=1
            )
            if duplicate:
                raise ValidationError(
                    _(
                        "Document code %(code)s is already used by %(company)s.",
                        code=code,
                        company=duplicate.name,
                    )
                )

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        # Runs after super(), so the warehouses and journals the new company needs
        # already exist by the time the numbering lines are built.
        for company in companies.filtered("cc_doc_code"):
            self.env["cc.doc.sequence"]._generate_for_company(company)
        return companies

    def write(self, vals):
        result = super().write(vals)
        if vals.get("cc_doc_code"):
            # Fill in whatever is missing; prefixes already edited by hand are kept.
            for company in self:
                self.env["cc.doc.sequence"]._generate_for_company(company)
        return result

    def action_cc_doc_sequences(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Document Numbering"),
            "res_model": "cc.doc.sequence",
            "view_mode": "list,form",
            "domain": [("company_id", "=", self.id)],
            "context": {"default_company_id": self.id, "search_default_group_category": 1},
        }
