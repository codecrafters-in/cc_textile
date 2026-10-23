from odoo import _, models
from odoo.exceptions import UserError
from odoo.tools import SQL

from .cc_doc_sequence import ENGINE_ACCOUNT_MOVE, ENGINE_IR_SEQUENCE

# (journal type, code suffix, name, extra values)
# The company code plus the suffix gives the journal code: MC + S -> MCS, whose
# invoices are numbered MCS/26-27/0001 by the standard accounting engine.
COMPANY_JOURNALS = [
    ("sale", "S", "Sales", {"refund_sequence": True}),
    ("purchase", "P", "Purchases", {"refund_sequence": True}),
    ("general", "M", "Miscellaneous Operations", {}),
    ("cash", "C", "Cash", {}),
]

# Company-dependent settings a branch does not inherit from its parent in Odoo:
# without them its rounding lines have no account, its stock is valued another
# way, its products and partners book elsewhere. Copied from the parent wherever
# the branch has no value of its own.
INHERITED_PROPERTIES = {
    "account.cash.rounding": ["profit_account_id", "loss_account_id"],
    "product.category": [
        "property_cost_method",
        "property_valuation",
        "property_account_income_categ_id",
        "property_account_expense_categ_id",
        "property_stock_account_input_categ_id",
        "property_stock_account_output_categ_id",
        "property_stock_valuation_account_id",
        "property_stock_journal",
    ],
    "product.template": ["property_account_income_id", "property_account_expense_id"],
    "res.partner": [
        "property_account_receivable_id",
        "property_account_payable_id",
        "property_payment_term_id",
        "property_supplier_payment_term_id",
    ],
}

# Own journals sort before the parent's ones, which a branch can see too: every
# default-journal lookup (invoices, payments, entries) then lands on the company's
# own book instead of its parent's.
OWN_JOURNAL_SEQUENCE = 1


class ResCompany(models.Model):
    _inherit = "res.company"

    def _cc_own_journal_domain(self, journal_type):
        """Domain of the company's own day-to-day journals of one type.

        Extended by modules that keep hidden journals of the same type (the CH
        books), so they are never mistaken for the company's regular book.
        """
        self.ensure_one()
        return [("company_id", "=", self.id), ("type", "=", journal_type)]

    def _cc_own_journal(self, journal_type):
        self.ensure_one()
        return self.env["account.journal"].sudo().search(self._cc_own_journal_domain(journal_type), limit=1)

    def _cc_parent_journal(self, journal_type):
        """Closest ancestor's own journal of this type, or an empty recordset."""
        self.ensure_one()
        for ancestor in reversed(self.parent_ids - self):
            journal = ancestor._cc_own_journal(journal_type)
            if journal:
                return journal
        return self.env["account.journal"]

    def _cc_setup_company_books(self):
        """Give each company its own journals and document numbering.

        Branches share their parent's chart of accounts but must not share its
        journals: a separate sales / purchase / miscellaneous / cash journal per
        company keeps every company's books, numbers and year-end apart. Safe to
        run any number of times -- only what is missing is created.
        """
        Journal = self.env["account.journal"].sudo().with_context(active_test=False)
        Sequence = self.env["cc.doc.sequence"]
        ir_sequence_types = [
            key for key, info in Sequence._get_doc_types().items() if info["engine"] == ENGINE_IR_SEQUENCE
        ]
        journals = Journal.browse()
        for company in self.sudo():
            # A root company without a code keeps Odoo's own journal names and
            # codes; a branch needs one to tell its journals from its parent's.
            if company.parent_id and not company.cc_doc_code:
                raise UserError(_("Set a Document Code on %s before setting up its books.", company.name))
            for journal_type, suffix, name, extra in COMPANY_JOURNALS:
                journal = Journal.search(company._cc_own_journal_domain(journal_type), limit=1)
                if not journal:
                    vals = {
                        "name": "%s (%s)" % (name, company.cc_doc_code) if company.cc_doc_code else name,
                        "type": journal_type,
                        "company_id": company.id,
                        **extra,
                    }
                    if company.cc_doc_code:
                        vals["code"] = company._cc_company_journal_code(suffix)
                    if journal_type in ("sale", "purchase"):
                        # Income / expense accounts live in the shared chart: book
                        # into the same ones the parent's journal uses.
                        parent_journal = company._cc_parent_journal(journal_type)
                        if parent_journal.default_account_id:
                            vals["default_account_id"] = parent_journal.default_account_id.id
                    journal = Journal.with_company(company).create(vals)
                if company.parent_id and journal.sequence != OWN_JOURNAL_SEQUENCE:
                    journal.sequence = OWN_JOURNAL_SEQUENCE
                journals |= journal
            if company.parent_id:
                company._cc_inherit_parent_properties()
            # Root companies keep the global series they have always used; their
            # numbers are not renamed mid-year.
            if company.parent_id:
                Sequence._generate_for_company(company, doc_types=ir_sequence_types)
            # With journals of its own, invoices and bills follow the journal's
            # financial-year series (MCS/26-27/0001); a per-company prefix on a
            # shared journal is no longer needed and would never reset.
            Sequence.sudo().search([
                ("company_id", "=", company.id),
                ("engine", "=", ENGINE_ACCOUNT_MOVE),
            ]).write({"active": False})
        return journals

    def _cc_inherit_parent_properties(self):
        """Copy the parent's company-dependent values the branch has none of."""
        self.ensure_one()
        parent_key, own_key = str(self.parent_id.id), str(self.id)
        for model_name, field_names in INHERITED_PROPERTIES.items():
            model = self.env.get(model_name)
            if model is None:
                continue
            for field_name in field_names:
                field = model._fields.get(field_name)
                if not field or not field.company_dependent:
                    continue
                self.env.flush_all()
                self.env.cr.execute(
                    SQL(
                        "UPDATE %(table)s SET %(column)s = %(column)s || jsonb_build_object(%(own)s, %(column)s -> %(parent)s) "
                        "WHERE %(column)s ? %(parent)s AND NOT %(column)s ? %(own)s",
                        table=SQL.identifier(model._table),
                        column=SQL.identifier(field_name),
                        own=own_key,
                        parent=parent_key,
                    )
                )
        self.env.invalidate_all()

    def _cc_company_journal_code(self, suffix):
        """Journal code for this company: document code + suffix, at most 5 characters."""
        self.ensure_one()
        code = ("%s%s" % (self.cc_doc_code, suffix)).upper()
        if len(code) > 5:
            raise UserError(_(
                "Journal code %(code)s is longer than 5 characters; shorten the Document Code of %(company)s.",
                code=code,
                company=self.name,
            ))
        clash = self.env["account.journal"].sudo().with_context(active_test=False).search(
            [("code", "=", code), ("company_id", "child_of", self.root_id.id)], limit=1
        )
        if clash:
            raise UserError(_(
                "Journal code %(code)s is already used by %(journal)s (%(company)s).",
                code=code,
                journal=clash.name,
                company=clash.company_id.name,
            ))
        return code

    def action_cc_setup_company_books(self):
        journals = self._cc_setup_company_books()
        return {
            "type": "ir.actions.act_window",
            "name": _("Company Journals"),
            "res_model": "account.journal",
            "view_mode": "list,form",
            "domain": [("id", "in", journals.ids)],
        }
