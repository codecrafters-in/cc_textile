from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class AccountMove(models.Model):
    _inherit = "account.move"

    def _search_default_journal(self):
        """EXTENDS account.

        A branch can see its parent's journals; once it has a journal of its own for
        the same type, that one is always the default.
        """
        journal = super()._search_default_journal()
        company = self.company_id or self.env.company
        if journal and journal.company_id != company and not self.statement_line_ids:
            own = company._cc_own_journal(journal.type)
            if own:
                return own
        return journal

    @api.constrains("journal_id", "company_id")
    def _check_cc_own_company_journal(self):
        """Invoices and bills of a company with its own book stay in that book."""
        for move in self:
            journal = move.journal_id
            if not move.is_invoice(include_receipts=True) or not journal or journal.company_id == move.company_id:
                continue
            own = move.company_id._cc_own_journal(journal.type)
            if own:
                raise ValidationError(_(
                    "%(move)s belongs to %(company)s, which keeps its own %(type)s journal "
                    "%(own)s; it cannot be recorded in %(journal)s of %(other)s.",
                    move=move.display_name,
                    company=move.company_id.name,
                    type=journal.type,
                    own=own.display_name,
                    journal=journal.display_name,
                    other=journal.company_id.name,
                ))

    def _cc_doc_config(self):
        """Numbering line covering this move, or an empty recordset."""
        self.ensure_one()
        if not self.company_id or not self.journal_id or not self.move_type:
            return self.env["cc.doc.sequence"].browse()
        return self.env["cc.doc.sequence"]._get_move_config(self.company_id, self.move_type)

    def _cc_doc_prefix(self, config):
        self.ensure_one()
        move_date = self.date or self.invoice_date or fields.Date.context_today(self)
        return config._render_prefix(date=move_date)

    def _get_last_sequence_domain(self, relaxed=False):
        """EXTENDS account sequence.mixin.

        Give each company its own numbering inside a shared journal.  Branch
        companies share their parent's chart of accounts and therefore its
        journals, so Odoo's own domain -- which keys on the journal alone -- would
        let all of them draw from a single series.

        Two conditions are added on top of whatever the standard domain built, so
        every split Odoo already applies (credit notes, payments, self-billing,
        the period window) keeps working untouched:

        * ``company_id`` separates the companies sharing the journal;
        * ``sequence_prefix`` confines the search to this company's own series,
          which is what lets a company move onto its new prefix without renaming
          or disturbing the numbers it issued before.
        """
        where_string, param = super()._get_last_sequence_domain(relaxed)
        if not self.date or not self.journal_id or not self.company_id:
            return where_string, param
        config = self._cc_doc_config()
        if not config:
            return where_string, param

        # A move that already carries a number is measured against its own stored
        # prefix, so documents numbered before this module was configured keep
        # behaving exactly as they did.
        name = self[self._sequence_field]
        prefix = self.sequence_prefix if name and name != "/" else None
        where_string += (
            " AND company_id = %(cc_doc_company_id)s AND sequence_prefix = %(cc_doc_prefix)s "
        )
        param["cc_doc_company_id"] = self.company_id.id
        param["cc_doc_prefix"] = prefix or self._cc_doc_prefix(config)
        return where_string, param

    def _get_starting_sequence(self):
        """EXTENDS account sequence.mixin.

        Seed the first number of a configured series.  Everything else -- parsing,
        incrementing and locking -- stays with the standard mixin.
        """
        starting_sequence = super()._get_starting_sequence()
        if not self.journal_id or not self.company_id:
            return starting_sequence
        config = self._cc_doc_config()
        if not config:
            return starting_sequence
        # Starts at zero; the mixin increments it to produce the first number.
        return "%s%s" % (self._cc_doc_prefix(config), "0" * config.padding)
