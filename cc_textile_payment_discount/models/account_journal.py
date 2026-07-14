from odoo import _, api, models


class AccountJournal(models.Model):
    _inherit = "account.journal"

    @api.model
    def _cc_get_or_create_general_journal(self, company):
        """Return the accounting company's Miscellaneous (general) journal, creating
        one if missing.

        Journals belong to the accounting (root) company; branches share them. So we
        always resolve against ``company.root_id`` to avoid creating duplicates and to
        find the journal a branch actually uses.
        """
        company = company.root_id or company
        journal = self.search(
            [("type", "=", "general"), ("company_id", "=", company.id)], limit=1
        )
        if journal:
            return journal

        code = "MISC"
        suffix = 1
        while self.search_count([("code", "=", code), ("company_id", "=", company.id)]):
            code = "MSC%d" % suffix
            suffix += 1
        return self.create({
            "name": _("Miscellaneous Operations"),
            "code": code,
            "type": "general",
            "company_id": company.id,
        })
