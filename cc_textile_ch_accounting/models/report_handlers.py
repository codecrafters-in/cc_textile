from odoo import _, api, fields, models

CH_GROUP = "cc_textile_ch_accounting.group_ch_accounts"


class AccountReport(models.Model):
    _inherit = "account.report"

    cc_ch_book = fields.Selection(
        [("ch", "CH (Kachha) only"), ("combined", "WT + CH")],
        string="CH Book",
        copy=False,
        help="Set on the CH Books report variants: which books the variant reads.",
    )

    def _is_available_for(self, options):
        reports = super()._is_available_for(options)
        if not self.env.user.has_group(CH_GROUP):
            reports = reports.filtered(lambda report: not report.cc_ch_book)
        return reports

    @api.model
    def _cc_ch_open_report(self, xmlid, partner=None, ledger=None, name=None, path=None):
        """Client action opening a report, optionally for one partner and/or on
        one of the CH multi-ledgers ('pakka', 'combined', 'kachha').

        ``path`` is the path of a stored action reopening the same report: without
        it the URL only keeps the 'account_report' tag, and a reload (or company
        switch) opens the client action without any report_id."""
        report = self.env.ref(xmlid)
        action = {
            "type": "ir.actions.client",
            "tag": "account_report",
            "name": name or report.name,
            "context": {"report_id": report.id},
        }
        if path:
            action["path"] = path
        options = {}
        if partner:
            options.update({
                "partner_ids": (partner | partner.commercial_partner_id).ids,
                "unfold_all": True,
            })
        if ledger:
            root = self.env.company._cc_ch_root()
            group = self.env["account.journal.group"].search(
                [("cc_ch_role", "=", ledger), ("company_id", "=", root.id)], limit=1
            )
            if group:
                options.update({
                    "__journal_group_action": {"action": "add", "id": group.id},
                    "not_reset_journals_filter": True,
                })
        if options:
            action["params"] = {"options": options, "ignore_session": True}
        return action

    @api.model
    def _cc_ch_fill_variants(self):
        """The CH variants are declared in XML (name, root, handler, book); copy
        the columns and lines of their root report into them once."""
        variants = self.sudo().search([("cc_ch_book", "!=", False)])
        for variant in variants:
            root = variant.root_report_id
            if not root:
                continue
            if not variant.column_ids:
                root.column_ids.copy({"report_id": variant.id})
            if not variant.line_ids and root.line_ids:
                code_mapping = {}
                for line in root.line_ids.filtered(lambda line: not line.parent_id):
                    line._copy_hierarchy(variant, code_mapping=code_mapping)
        return True


class CcChReportMixin(models.AbstractModel):
    _name = "cc.ch.report.mixin"
    _description = "CH Books report helpers"

    def _cc_ch_party_domain(self, report):
        if report.cc_ch_book == "ch":
            return [("journal_id.cc_textile_is_kachha", "=", True)]
        if report.cc_ch_book == "combined":
            # Pakka trade items plus everything kachha; pakka non-trade (tax
            # current accounts…) stays out, as in the standard ledger.
            return ["|", ("account_id.non_trade", "=", False), ("journal_id.cc_textile_is_kachha", "=", True)]
        return []

    def _cc_ch_select_all_account_types(self, report, options, previous_options):
        if report.cc_ch_book and previous_options.get("report_id") != report.id:
            for option in options.get("account_type", []):
                option["selected"] = True


class CcChPartnerLedgerHandler(models.AbstractModel):
    _name = "cc.ch.partner.ledger.report.handler"
    _inherit = ["account.partner.ledger.report.handler", "cc.ch.report.mixin"]
    _description = "CH Party Ledger Handler"

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options=previous_options)
        self._cc_ch_select_all_account_types(report, options, previous_options)
        options["forced_domain"] = options.get("forced_domain", []) + self._cc_ch_party_domain(report)


class CcChAgedReceivableHandler(models.AbstractModel):
    _name = "cc.ch.aged.receivable.report.handler"
    _inherit = ["account.aged.receivable.report.handler", "cc.ch.report.mixin"]
    _description = "CH Aged Receivable Handler"

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options=previous_options)
        self._cc_ch_select_all_account_types(report, options, previous_options)
        options["forced_domain"] = options.get("forced_domain", []) + self._cc_ch_party_domain(report)


class CcChAgedPayableHandler(models.AbstractModel):
    _name = "cc.ch.aged.payable.report.handler"
    _inherit = ["account.aged.payable.report.handler", "cc.ch.report.mixin"]
    _description = "CH Aged Payable Handler"

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options=previous_options)
        self._cc_ch_select_all_account_types(report, options, previous_options)
        options["forced_domain"] = options.get("forced_domain", []) + self._cc_ch_party_domain(report)


class CcChCashBookHandler(models.AbstractModel):
    _name = "cc.ch.cash.book.report.handler"
    _inherit = ["account.general.ledger.report.handler", "cc.ch.report.mixin"]
    _description = "CH Cash Book Handler"

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options=previous_options)
        domain = [("account_id.account_type", "=", "asset_cash")]
        if report.cc_ch_book == "combined":
            companies = self.env["res.company"].browse(report.get_report_company_ids(options))
            wt_cash = companies.sudo().cc_ch_wt_cash_account_ids
            domain += ["|", ("account_id.cc_textile_is_kachha", "=", True), ("account_id", "in", wt_cash.ids)]
        else:
            domain += [("account_id.cc_textile_is_kachha", "=", True)]
        options["forced_domain"] = options.get("forced_domain", []) + domain
        if previous_options.get("report_id") != report.id:
            options["unfold_all"] = True


class AccountCustomerStatementHandler(models.AbstractModel):
    _inherit = "account.customer.statement.report.handler"

    def _custom_options_initializer(self, report, options, previous_options):
        # Statements go out to customers: never with kachha items.
        super()._custom_options_initializer(report, options, previous_options)
        options["forced_domain"] = options.get("forced_domain", []) + [("journal_id.cc_textile_is_kachha", "=", False)]


class AccountFollowupHandler(models.AbstractModel):
    _inherit = "account.followup.report.handler"

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options)
        options["forced_domain"] = options.get("forced_domain", []) + [("journal_id.cc_textile_is_kachha", "=", False)]
