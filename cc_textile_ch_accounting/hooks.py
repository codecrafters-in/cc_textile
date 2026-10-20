import logging

from odoo import Command
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    """Set up the CH books on every root company, give the report variants their
    columns / lines, and book the CH bills and payments that already exist."""
    from odoo.addons.cc_textile_payment_discount.hooks import _cc_account_creatable

    # Granted once at install; module updates must not re-grant it (the access
    # shortcut can take CH Books away from everybody).
    admin = env.ref("base.user_admin", raise_if_not_found=False)
    if admin:
        admin.group_ids = [Command.link(env.ref("cc_textile_ch_accounting.group_ch_accounts").id)]
    env["account.report"]._cc_ch_fill_variants()
    if not _cc_account_creatable(env):
        _logger.warning(
            "CH Books: accounts cannot be created during install (a later module owns a "
            "required account column); run CH Books › Settings › Set up books / Book existing CH."
        )
        return
    roots = env["res.company"].sudo().search([("parent_id", "=", False)])
    for root in roots.filtered("chart_template"):
        root._cc_ch_setup_books()
        env["cc.textile.ch.sync"]._cc_ch_backfill(root)


def uninstall_hook(env):
    env.cr.execute(
        """
        SELECT COUNT(*)
          FROM account_move move
          JOIN account_journal journal ON journal.id = move.journal_id
         WHERE journal.cc_textile_is_kachha
           AND move.state = 'posted'
        """
    )
    if env.cr.fetchone()[0]:
        raise UserError(
            "CH Books still has posted kachha entries. Without this module they would "
            "become visible to every accounting user; cancel them before uninstalling."
        )
