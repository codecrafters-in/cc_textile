from odoo import models

TREE_UNIQUE_CODES = "cc_tree_unique_codes"


class AccountJournal(models.Model):
    _inherit = "account.journal"

    def _create_default_account(self, company, journal_type, vals):
        """EXTENDS account.

        Odoo picks the first code free *in the company*, and two branches cannot see
        each other's accounts -- so both would get the same cash account code and the
        parent's consolidated reports would show it twice. Pick a code free in the
        whole company tree instead.
        """
        if company.parent_id or company.child_ids:
            self = self.with_context(**{TREE_UNIQUE_CODES: company.root_id.id})
        return super()._create_default_account(company, journal_type, vals)


class AccountAccount(models.Model):
    _inherit = "account.account"

    def _search_new_account_code(self, start_code, cache=None):
        root_id = self.env.context.get(TREE_UNIQUE_CODES)
        if root_id:
            root = self.env["res.company"].browse(root_id)
            used = self.sudo().with_company(root).with_context(active_test=False).search(
                [("company_ids", "child_of", root.id)]
            ).mapped("code")
            cache = set(cache or {start_code}) | set(used)
        return super()._search_new_account_code(start_code, cache=cache)
