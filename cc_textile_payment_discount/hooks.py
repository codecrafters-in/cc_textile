import logging

from odoo import Command

_logger = logging.getLogger(__name__)

DISCOUNT_ACCOUNT_NAME = "Discount Allowed / Kasar"


def _cc_provision_discount_account(env, root_company):
    """Find or create the shared customer-discount account on the accounting
    (root) company. Branches share the root company's chart of accounts, so the
    discount account is created once per root and reused by every branch."""
    Account = env["account.account"].with_company(root_company)
    existing = Account.search(
        [("company_ids", "in", root_company.id), ("name", "=", DISCOUNT_ACCOUNT_NAME)],
        limit=1,
    )
    if existing:
        return existing

    # Slot the new account near the company's existing expense accounts so the
    # generated code fits its chart of accounts; fall back to a sane default.
    template_account = Account.search(
        [("company_ids", "in", root_company.id), ("account_type", "=", "expense")],
        limit=1,
    )
    start_code = template_account.code or "600000"
    code = Account._search_new_account_code(start_code)
    return Account.create({
        "name": DISCOUNT_ACCOUNT_NAME,
        "code": code,
        "account_type": "expense",
        "company_ids": [Command.link(root_company.id)],
    })


def post_init_hook(env):
    """Auto-provision a shared discount account and ensure a general journal for
    every company (and its accounting root)."""
    for company in env["res.company"].search([]):
        try:
            root = company.root_id or company
            account = root.cc_discount_account_id
            if not account:
                account = _cc_provision_discount_account(env, root)
                root.cc_discount_account_id = account.id
            if not company.cc_discount_account_id:
                company.cc_discount_account_id = account.id
            # Journals live on the accounting (root) company; ensure one exists.
            env["account.journal"]._cc_get_or_create_general_journal(company)
        except Exception:  # noqa: BLE001 - never block install on a chart quirk
            _logger.warning(
                "cc_textile_payment_discount: could not fully provision the discount "
                "setup for company %s; configure it in Accounting Settings.",
                company.display_name,
                exc_info=True,
            )
