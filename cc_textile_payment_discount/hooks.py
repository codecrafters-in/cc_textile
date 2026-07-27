import logging

from odoo import Command

_logger = logging.getLogger(__name__)

DISCOUNT_ACCOUNT_NAME = "Discount Allowed / Kasar"
VENDOR_DISCOUNT_ACCOUNT_NAME = "Discount Received / Kasar"


def _cc_account_creatable(env):
    """Can account.account be created safely with the registry as it stands?

    During install/upgrade only the modules loaded so far are in the registry, but
    the table already carries every column of the previous load. Enterprise
    account_asset (which depends on `accountant`, so it loads after this module)
    adds a required `create_asset`: the ORM cannot fill a field it does not know,
    and the insert dies on the not-null column. Detect that and let the caller skip
    creating — the account is provisioned on first use instead
    (res.company._cc_textile_get_discount_account).
    """
    Account = env["account.account"]
    env.cr.execute(
        """
        SELECT column_name
          FROM information_schema.columns
         WHERE table_name = %s
           AND is_nullable = 'NO'
           AND column_default IS NULL
        """,
        (Account._table,),
    )
    required_columns = {row[0] for row in env.cr.fetchall()}
    known_columns = {
        field.name for field in Account._fields.values() if field.store and field.column_type
    }
    unmapped = required_columns - known_columns
    if unmapped:
        _logger.info(
            "cc_textile_payment_discount: account.account has required column(s) %s not yet "
            "in the registry (a module loading later owns them); the discount accounts will "
            "be created on first use instead.",
            ", ".join(sorted(unmapped)),
        )
        return False
    return True


def _cc_provision_account(env, root_company, name, account_type, fallback_code):
    """Find or create a shared discount account on the accounting (root) company.
    Branches share the root company's chart of accounts, so the account is created
    once per root and reused by every branch."""
    Account = env["account.account"].with_company(root_company)
    existing = Account.search(
        [("company_ids", "in", root_company.id), ("name", "=", name)],
        limit=1,
    )
    if existing:
        return existing
    if not _cc_account_creatable(env):
        return Account.browse()

    # Slot the new account near the company's existing accounts of the same type so
    # the generated code fits its chart of accounts; fall back to a sane default.
    template_account = Account.search(
        [("company_ids", "in", root_company.id), ("account_type", "=", account_type)],
        limit=1,
    )
    start_code = template_account.code or fallback_code
    code = Account._search_new_account_code(start_code)
    return Account.create({
        "name": name,
        "code": code,
        "account_type": account_type,
        "company_ids": [Command.link(root_company.id)],
    })


def _cc_provision_discount_account(env, root_company):
    return _cc_provision_account(env, root_company, DISCOUNT_ACCOUNT_NAME, "expense", "600000")


def _cc_provision_vendor_discount_account(env, root_company):
    return _cc_provision_account(env, root_company, VENDOR_DISCOUNT_ACCOUNT_NAME, "income_other", "700000")


def _cc_provision_company(env, company):
    """Provision both discount accounts (and the general journal) for one company.

    An account that could not be created yet is simply left unset; the wizard
    provisions it on first use.
    """
    root = company.root_id or company

    for field_name, provision in (
        ("cc_discount_account_id", _cc_provision_discount_account),
        ("cc_vendor_discount_account_id", _cc_provision_vendor_discount_account),
    ):
        account = root[field_name] or provision(env, root)
        if not account:
            continue
        if not root[field_name]:
            root[field_name] = account.id
        if not company[field_name]:
            company[field_name] = account.id

    # Journals live on the accounting (root) company; ensure one exists.
    env["account.journal"]._cc_get_or_create_general_journal(company)


def cc_provision_all_companies(env):
    """Provision every company, isolating each one in its own savepoint.

    A chart-of-accounts quirk on one company must neither block the install/upgrade
    nor poison the transaction for the companies that follow.
    """
    for company in env["res.company"].search([]):
        try:
            with env.cr.savepoint():
                _cc_provision_company(env, company)
        except Exception:  # noqa: BLE001 - never block install on a chart quirk
            _logger.warning(
                "cc_textile_payment_discount: could not fully provision the discount "
                "setup for company %s; configure it in Accounting Settings.",
                company.display_name,
                exc_info=True,
            )


def post_init_hook(env):
    """Auto-provision the shared customer/vendor discount accounts and ensure a
    general journal for every company (and its accounting root)."""
    cc_provision_all_companies(env)
