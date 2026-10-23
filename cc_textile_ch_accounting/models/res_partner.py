from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import SQL

CH_GROUP = "cc_textile_ch_accounting.group_ch_accounts"


class ResPartner(models.Model):
    _inherit = "res.partner"

    cc_ch_receivable = fields.Monetary(
        string="CH Receivable",
        compute="_compute_cc_ch_balances",
        groups=CH_GROUP,
        currency_field="currency_id",
    )
    cc_ch_payable = fields.Monetary(
        string="CH Payable",
        compute="_compute_cc_ch_balances",
        groups=CH_GROUP,
        currency_field="currency_id",
    )
    cc_ch_total_due = fields.Monetary(
        string="Total Due (WT + CH)",
        compute="_compute_cc_ch_balances",
        groups=CH_GROUP,
        currency_field="currency_id",
        help="Pakka receivable plus CH receivable.",
    )

    @api.depends_context("company", "allowed_company_ids")
    def _compute_cc_ch_balances(self):
        # CH Debtors / Creditors belong to the shared chart; the companies in use
        # decide whose dues are counted.
        root = self.env.company._cc_ch_root()
        receivable = root.cc_ch_receivable_account_id
        payable = root.cc_ch_payable_account_id
        data = {}
        if self.ids and (receivable or payable):
            groups = self.env["account.move.line"].sudo()._read_group(
                [
                    ("company_id", "in", self.env.companies.ids),
                    ("account_id", "in", (receivable | payable).ids),
                    ("partner_id", "in", self.ids),
                    ("parent_state", "=", "posted"),
                    ("reconciled", "=", False),
                ],
                ["partner_id", "account_id"],
                ["amount_residual:sum"],
            )
            for partner, account, amount in groups:
                data.setdefault(partner.id, {})[account.id] = amount
        for partner in self:
            values = data.get(partner.id, {})
            partner.cc_ch_receivable = values.get(receivable.id, 0.0)
            partner.cc_ch_payable = -values.get(payable.id, 0.0)
            partner.cc_ch_total_due = partner.credit + partner.cc_ch_receivable

    @api.depends_context("company", "allowed_company_ids")
    def _credit_debit_get(self):
        """Same as account's, but always WT-only: the standard query bypasses
        record rules, so without this the CH (kachha) dues would leak into Total
        Receivable / Payable and the credit-limit check for everybody.

        Also limited to the companies in use instead of the whole company tree:
        each company keeps its own books, so a branch's dues are not the parent's."""
        if not self.ids:
            self.debit = False
            self.credit = False
            return
        query = self.env["account.move.line"]._search([
            ("parent_state", "=", "posted"),
            ("company_id", "in", self.env.companies.ids),
            ("cc_textile_is_kachha", "=", False),
        ], bypass_access=True)
        self.env["account.move.line"].flush_model(
            ["account_id", "amount_residual", "company_id", "parent_state", "partner_id", "reconciled", "cc_textile_is_kachha"]
        )
        self.env["account.account"].flush_model(["account_type"])
        sql = SQL(
            """
            SELECT account_move_line.partner_id, a.account_type, SUM(account_move_line.amount_residual)
            FROM %s
            LEFT JOIN account_account a ON (account_move_line.account_id=a.id)
            WHERE a.account_type IN ('asset_receivable','liability_payable')
            AND account_move_line.partner_id IN %s
            AND account_move_line.reconciled IS NOT TRUE
            AND %s
            GROUP BY account_move_line.partner_id, a.account_type
            """,
            query.from_clause,
            tuple(self.ids),
            query.where_clause or SQL("TRUE"),
        )
        treated = self.browse()
        for pid, account_type, val in self.env.execute_query(sql):
            partner = self.browse(pid)
            if account_type == "asset_receivable":
                partner.credit = val
                if partner not in treated:
                    partner.debit = False
                    treated |= partner
            elif account_type == "liability_payable":
                partner.debit = -val
                if partner not in treated:
                    partner.credit = False
                    treated |= partner
        remaining = self - treated
        remaining.debit = False
        remaining.credit = False

    def _get_unreconciled_aml_domain(self):
        # Follow-ups, Total Due / Overdue stay on the pakka books.
        return Domain.AND([super()._get_unreconciled_aml_domain(), Domain("cc_textile_is_kachha", "=", False)])

    def action_cc_ch_open_party_ledger(self):
        self.ensure_one()
        return self.env["account.report"]._cc_ch_open_report(
            "cc_textile_ch_accounting.ch_party_ledger_combined", partner=self, path="ch-party-ledger"
        )
