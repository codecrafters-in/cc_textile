from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Re-arm the bundle backfill cron for the ct_price phase only.

    Kits priced purely through customer-type pricelist rules carry
    ``list_price = 0``, which is what the website price filter reads. The new
    phase seeds it from the highest managed rule; the category phases keep
    their finished cursors, so the cron only does the price work and then
    switches itself off again.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['cc.textile.bundle']._cc_textile_backfill_restart(phases=['ct_price'])
