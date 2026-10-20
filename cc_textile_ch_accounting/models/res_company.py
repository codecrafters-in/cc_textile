import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

CH_GROUP = "cc_textile_ch_accounting.group_ch_accounts"

# (company field, code, name, account_type, extra values)
CH_ACCOUNTS = [
    ("cc_ch_cash_account_id", "CH1000", "CH Cash in Hand", "asset_cash", {}),
    ("cc_ch_bank_account_id", "CH1100", "CH Bank / UPI", "asset_cash", {}),
    ("cc_ch_receivable_account_id", "CH1200", "CH Debtors", "asset_receivable", {"reconcile": True, "non_trade": True}),
    ("cc_ch_payable_account_id", "CH2000", "CH Creditors", "liability_payable", {"reconcile": True, "non_trade": True}),
    ("cc_ch_opening_account_id", "CH3000", "CH Opening Balance", "equity", {}),
    ("cc_ch_capital_account_id", "CH3100", "CH Capital", "equity", {}),
    ("cc_ch_drawings_account_id", "CH3200", "CH Drawings", "equity", {}),
    ("cc_ch_income_account_id", "CH4000", "CH Sales", "income", {}),
    ("cc_ch_discount_received_account_id", "CH4100", "CH Discount / Kasar Received", "income_other", {}),
    ("cc_ch_other_income_account_id", "CH4900", "CH Other Income", "income_other", {}),
    ("cc_ch_expense_account_id", "CH5000", "CH Purchases", "expense_direct_cost", {}),
    ("cc_ch_deduction_account_id", "CH6100", "CH Vatav / Discount Allowed", "expense", {}),
    (None, "CH6105", "CH Kasar Allowed", "expense", {}),
    (None, "CH6110", "CH Aadat / Agadia", "expense", {}),
    (None, "CH6120", "CH Hamali", "expense", {}),
    (None, "CH6130", "CH Freight", "expense", {}),
    (None, "CH6140", "CH Bank Charges", "expense", {}),
    (None, "CH6190", "CH Other Deductions", "expense", {}),
    ("cc_ch_cash_expense_account_id", "CH6200", "CH Cash Expenses", "expense", {}),
    ("cc_ch_commission_account_id", "CH6300", "CH Agent Commission", "expense", {}),
]

# Inter-book clearing is deliberately NOT kachha: the WT side posts against it too.
CLEARING_ACCOUNT = ("cc_ch_clearing_account_id", "CH9000", "Inter-Book Clearing (WT-CH)", "asset_current", {})

# deduction type xmlid -> sales-side expense account code
DEDUCTION_ACCOUNT_CODES = {
    "cc_textile_small_bills.deduction_type_discount": "CH6100",
    "cc_textile_ch_accounting.deduction_type_vatav": "CH6100",
    "cc_textile_ch_accounting.deduction_type_kasar": "CH6105",
    "cc_textile_small_bills.deduction_type_aadat": "CH6110",
    "cc_textile_small_bills.deduction_type_hamali": "CH6120",
    "cc_textile_small_bills.deduction_type_freight": "CH6130",
    "cc_textile_small_bills.deduction_type_bank_charges": "CH6140",
    "cc_textile_small_bills.deduction_type_other": "CH6190",
}

# (company field, code, name, type, default account field)
CH_JOURNALS = [
    ("cc_ch_sale_journal_id", "CHS", "CH Sales", "general", None),
    ("cc_ch_purchase_journal_id", "CHP", "CH Purchases", "general", None),
    ("cc_ch_cash_journal_id", "CHC", "CH Cash", "cash", "cc_ch_cash_account_id"),
    ("cc_ch_bank_journal_id", "CHB", "CH Bank / UPI", "cash", "cc_ch_bank_account_id"),
    ("cc_ch_misc_journal_id", "CHM", "CH Misc / Opening", "general", None),
]

CH_LEDGERS = [
    ("pakka", "Pakka (WT)", 1, False),
    ("combined", "Pakka + Kachha (WT + CH)", 2, True),
    ("kachha", "Kachha (CH) only", 3, True),
]


def _account_field(string):
    return fields.Many2one("account.account", string=string, groups=CH_GROUP, copy=False)


def _journal_field(string):
    return fields.Many2one("account.journal", string=string, groups=CH_GROUP, copy=False)


class ResCompany(models.Model):
    _inherit = "res.company"

    cc_ch_sale_journal_id = _journal_field("CH Sales Journal")
    cc_ch_purchase_journal_id = _journal_field("CH Purchase Journal")
    cc_ch_cash_journal_id = _journal_field("CH Cash Journal")
    cc_ch_bank_journal_id = _journal_field("CH Bank / UPI Journal")
    cc_ch_misc_journal_id = _journal_field("CH Misc / Opening Journal")

    cc_ch_cash_account_id = _account_field("CH Cash in Hand")
    cc_ch_bank_account_id = _account_field("CH Bank / UPI")
    cc_ch_receivable_account_id = _account_field("CH Debtors")
    cc_ch_payable_account_id = _account_field("CH Creditors")
    cc_ch_opening_account_id = _account_field("CH Opening Balance")
    cc_ch_capital_account_id = _account_field("CH Capital")
    cc_ch_drawings_account_id = _account_field("CH Drawings")
    cc_ch_income_account_id = _account_field("CH Sales Account")
    cc_ch_discount_received_account_id = _account_field("CH Discount / Kasar Received")
    cc_ch_other_income_account_id = _account_field("CH Other Income")
    cc_ch_expense_account_id = _account_field("CH Purchases Account")
    cc_ch_deduction_account_id = _account_field("CH Default Deduction Account")
    cc_ch_cash_expense_account_id = _account_field("CH Cash Expenses")
    cc_ch_clearing_account_id = _account_field("Inter-Book Clearing")
    cc_ch_commission_account_id = _account_field("CH Agent Commission")
    cc_ch_book_commission = fields.Boolean(
        string="Book agent commission in CH books",
        default=True,
        groups=CH_GROUP,
        help="Confirmed commission payouts are booked as a CH expense payable to the agent, "
        "and payout payments are paid from CH cash / bank.",
    )
    cc_ch_wt_cash_account_ids = fields.Many2many(
        "account.account",
        "res_company_cc_ch_wt_cash_account_rel",
        "company_id",
        "account_id",
        string="WT Cash Accounts",
        groups=CH_GROUP,
        help="Pakka cash-in-hand accounts shown next to CH cash in the combined cash book.",
    )
    cc_ch_upi_journal_method = fields.Selection(
        [("cash", "CH Cash"), ("bank", "CH Bank / UPI")],
        string="UPI receipts go to",
        default="bank",
        groups=CH_GROUP,
    )
    cc_ch_other_journal_method = fields.Selection(
        [("cash", "CH Cash"), ("bank", "CH Bank / UPI")],
        string="'Other' receipts go to",
        default="cash",
        groups=CH_GROUP,
    )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _cc_ch_root(self):
        self.ensure_one()
        return (self.root_id or self).sudo()

    def _cc_ch_books(self):
        """The root company carrying the CH books, set up on first use."""
        root = self._cc_ch_root()
        required = [spec[0] for spec in CH_ACCOUNTS if spec[0]] + [spec[0] for spec in CH_JOURNALS]
        if any(not root[field_name] for field_name in required):
            root._cc_ch_setup_books()
        return root

    def _cc_ch_journal_for_method(self, method):
        root = self._cc_ch_books()
        if method == "upi":
            method = root.cc_ch_upi_journal_method or "bank"
        elif method == "other":
            method = root.cc_ch_other_journal_method or "cash"
        return root.cc_ch_bank_journal_id if method == "bank" else root.cc_ch_cash_journal_id

    def _cc_ch_deduction_account(self, deduction_type, side):
        root = self._cc_ch_books()
        deduction_type = deduction_type.with_company(root)
        if side == "customer":
            return deduction_type.cc_ch_sale_account_id or root.cc_ch_deduction_account_id
        return deduction_type.cc_ch_purchase_account_id or root.cc_ch_discount_received_account_id

    # ------------------------------------------------------------------
    # Setup
    # ------------------------------------------------------------------
    def action_cc_ch_setup_books(self):
        for company in self:
            company._cc_ch_root()._cc_ch_setup_books()
        return True

    def _cc_ch_setup_books(self):
        """Create (or find) the CH accounts, journals and multi-ledgers on the root
        company. Safe to run any number of times."""
        from odoo.addons.cc_textile_payment_discount.hooks import _cc_account_creatable

        self.ensure_one()
        root = self._cc_ch_root()
        env = root.env
        Account = env["account.account"].sudo().with_company(root).with_context(active_test=False)
        if not _cc_account_creatable(env):
            raise UserError(_("The chart of accounts cannot be extended right now; retry from CH Books › Settings."))

        def ensure_account(spec, kachha=True):
            field_name, code, name, account_type, extra = spec
            account = Account.search([("company_ids", "in", root.id), ("code", "=", code)], limit=1)
            if not account:
                account = Account.create({
                    "code": code,
                    "name": name,
                    "account_type": account_type,
                    "company_ids": [fields.Command.link(root.id)],
                    "tax_ids": [fields.Command.clear()],
                    "cc_textile_is_kachha": kachha,
                    **extra,
                })
            elif account.cc_textile_is_kachha != kachha:
                account.cc_textile_is_kachha = kachha
            if field_name and not root[field_name]:
                root[field_name] = account
            return account

        accounts_by_code = {}
        for spec in CH_ACCOUNTS:
            accounts_by_code[spec[1]] = ensure_account(spec)
        ensure_account(CLEARING_ACCOUNT, kachha=False)

        Journal = env["account.journal"].sudo().with_context(active_test=False)
        for field_name, code, name, journal_type, account_field in CH_JOURNALS:
            journal = root[field_name]
            if not journal:
                journal = Journal.search([("company_id", "=", root.id), ("code", "=", code)], limit=1)
            if not journal:
                vals = {
                    "name": name,
                    "code": code,
                    "type": journal_type,
                    "company_id": root.id,
                    "cc_textile_is_kachha": True,
                    "show_on_dashboard": False,
                }
                if account_field:
                    vals["default_account_id"] = root[account_field].id
                journal = Journal.create(vals)
            elif not journal.cc_textile_is_kachha:
                journal.cc_textile_is_kachha = True
            if not root[field_name]:
                root[field_name] = journal

        if not root.cc_ch_wt_cash_account_ids:
            bank_defaults = Journal.search([
                ("company_id", "parent_of", root.id),
                ("type", "=", "bank"),
            ]).default_account_id
            root.cc_ch_wt_cash_account_ids = Account.search([
                ("company_ids", "in", root.id),
                ("account_type", "=", "asset_cash"),
                ("cc_textile_is_kachha", "=", False),
                ("id", "not in", bank_defaults.ids),
            ])

        Ledger = env["account.journal.group"].sudo().with_context(active_test=False)
        for role, name, sequence, kachha in CH_LEDGERS:
            ledger = Ledger.search([("company_id", "=", root.id), ("cc_ch_role", "=", role)], limit=1)
            if not ledger:
                ledger = Ledger.search([("company_id", "=", root.id), ("name", "=", name)], limit=1)
            if not ledger:
                Ledger.create({
                    "name": name,
                    "company_id": root.id,
                    "sequence": sequence,
                    "cc_ch_role": role,
                    "cc_textile_is_kachha": kachha,
                })
            else:
                ledger.write({"cc_ch_role": role, "cc_textile_is_kachha": kachha})
        # The Pakka ledger must be the first one so reports open on it by default.
        others = Ledger.search([("company_id", "parent_of", root.id), ("cc_ch_role", "=", False)])
        others.filtered(lambda group: group.sequence <= 3).write({"sequence": 10})
        Ledger._cc_ch_sync_ledgers()

        DeductionType = env["cc.textile.small.bill.deduction.type"].sudo().with_company(root)
        for xmlid, code in DEDUCTION_ACCOUNT_CODES.items():
            deduction_type = env.ref(xmlid, raise_if_not_found=False)
            if not deduction_type:
                continue
            deduction_type = DeductionType.browse(deduction_type.id)
            if not deduction_type.cc_ch_sale_account_id:
                deduction_type.cc_ch_sale_account_id = accounts_by_code[code]
            if not deduction_type.cc_ch_purchase_account_id:
                deduction_type.cc_ch_purchase_account_id = root.cc_ch_discount_received_account_id
        return True
