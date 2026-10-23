from odoo import api, fields, models


class AccountJournal(models.Model):
    _inherit = "account.journal"

    cc_textile_is_kachha = fields.Boolean(
        string="Kachha (CH) Journal",
        copy=False,
        index=True,
        help="Entries of this journal belong to the CH (kachha) books: they are hidden "
        "from everybody outside CH Books and left out of the Pakka multi-ledger.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        journals = super().create(vals_list)
        self.env["account.journal.group"]._cc_ch_sync_ledgers()
        return journals

    def write(self, vals):
        result = super().write(vals)
        if "cc_textile_is_kachha" in vals or "company_id" in vals:
            self.env["account.journal.group"]._cc_ch_sync_ledgers()
        return result


class AccountJournalGroup(models.Model):
    _inherit = "account.journal.group"

    cc_textile_is_kachha = fields.Boolean(
        string="Shows Kachha",
        copy=False,
        help="This multi-ledger shows CH (kachha) entries; only CH Books users see it.",
    )
    cc_ch_role = fields.Selection(
        [("pakka", "Pakka only"), ("combined", "Pakka + Kachha"), ("kachha", "Kachha only")],
        string="CH Ledger Role",
        copy=False,
        help="Set on the multi-ledgers created by CH Books; their excluded journals are "
        "kept in step whenever a journal is created or flagged.",
    )

    @api.model
    def _cc_ch_sync_ledgers(self):
        groups = self.sudo().with_context(active_test=False).search([("cc_ch_role", "!=", False)])
        if not groups:
            return
        Journal = self.env["account.journal"].sudo().with_context(active_test=False)
        for group in groups:
            # Every company of the tree: a branch keeps CH journals of its own.
            company_domain = [("company_id", "child_of", group.company_id.root_id.id)] if group.company_id else []
            if group.cc_ch_role == "pakka":
                excluded = Journal.search(company_domain + [("cc_textile_is_kachha", "=", True)])
            elif group.cc_ch_role == "kachha":
                excluded = Journal.search(company_domain + [("cc_textile_is_kachha", "=", False)])
            else:
                excluded = Journal.browse()
            if set(excluded.ids) != set(group.excluded_journal_ids.ids):
                group.excluded_journal_ids = [fields.Command.set(excluded.ids)]


class AccountAccount(models.Model):
    _inherit = "account.account"

    cc_textile_is_kachha = fields.Boolean(
        string="Kachha (CH) Account",
        copy=False,
        index=True,
        help="Account of the CH (kachha) books, hidden from everybody outside CH Books.",
    )
