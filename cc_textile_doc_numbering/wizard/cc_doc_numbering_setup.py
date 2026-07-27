import re

from odoo import _, api, fields, models


class CcDocNumberingSetup(models.TransientModel):
    _name = "cc.doc.numbering.setup"
    _description = "Set Up Document Numbering"

    line_ids = fields.One2many(
        "cc.doc.numbering.setup.line",
        "setup_id",
        string="Companies",
        default=lambda self: self._default_line_ids(),
    )
    overwrite = fields.Boolean(
        string="Reset edited prefixes",
        help="Rebuild every prefix from the company code, discarding prefixes that "
        "were edited by hand. Leave off to only fill in what is missing.",
    )

    @api.model
    def _default_line_ids(self):
        companies = self.env["res.company"].sudo().search([])
        suggestions = self._suggest_codes(companies)
        return [
            fields.Command.create(
                {
                    "company_id": company.id,
                    "cc_doc_code": company.cc_doc_code or suggestions.get(company.id),
                }
            )
            for company in companies
        ]

    @api.model
    def _suggest_codes(self, companies):
        """Propose a short code per company from its name initials.

        "Aura" -> A, "Aura Creation" -> AC.  When two companies would land on the
        same code ("Aura Creation" and "Aura Collection"), the last word grows a
        letter at a time until they differ.
        """
        taken = {
            code.upper()
            for code in self.env["res.company"].sudo().search([]).mapped("cc_doc_code")
            if code
        }
        suggestions = {}
        for company in companies:
            if company.cc_doc_code:
                continue
            words = [word for word in re.split(r"[^A-Za-z0-9]+", company.name or "") if word]
            if not words:
                continue
            base = "".join(word[0] for word in words).upper()
            candidate, last = base, words[-1]
            for extra in range(1, len(last)):
                if candidate not in taken:
                    break
                candidate = (base + last[1 : 1 + extra]).upper()
            suffix = 2
            while candidate in taken:
                candidate = "%s%s" % (base, suffix)
                suffix += 1
            taken.add(candidate)
            suggestions[company.id] = candidate
        return suggestions

    def action_apply(self):
        self.ensure_one()
        config = self.env["cc.doc.sequence"]
        for line in self.line_ids:
            if not line.cc_doc_code:
                continue
            if line.company_id.cc_doc_code != line.cc_doc_code:
                line.company_id.sudo().cc_doc_code = line.cc_doc_code
            config._generate_for_company(line.company_id, overwrite=self.overwrite)
        return {
            "type": "ir.actions.act_window",
            "name": _("Document Numbering"),
            "res_model": "cc.doc.sequence",
            "view_mode": "list,form",
            "context": {"search_default_group_company": 1, "search_default_group_category": 1},
        }


class CcDocNumberingSetupLine(models.TransientModel):
    _name = "cc.doc.numbering.setup.line"
    _description = "Set Up Document Numbering Line"
    _order = "company_id"

    setup_id = fields.Many2one("cc.doc.numbering.setup", required=True, ondelete="cascade")
    # Not readonly on the model: the web client drops readonly values when it saves,
    # which would leave the line without its company. The view pins it instead.
    company_id = fields.Many2one("res.company", string="Company", required=True)
    cc_doc_code = fields.Char(string="Code")
    preview = fields.Char(compute="_compute_preview", string="Example Numbers")

    @api.depends("cc_doc_code")
    def _compute_preview(self):
        for line in self:
            code = line.cc_doc_code
            if not code:
                line.preview = False
                continue
            line.preview = "  ".join(
                "%s/%s/0001" % (code, doc_code) for doc_code in ("SO", "INV", "PO", "BILL")
            )
