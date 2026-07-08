from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Make already-created bundle/set kit products purchasable.

    Buying a bundle/set kit explodes (via purchase_mrp) into the underlying
    garment pieces on receipt, so the kit products must allow purchasing.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    kits = env['product.template'].search([
        ('cc_textile_bundle_id', '!=', False),
        ('purchase_ok', '=', False),
    ])
    if kits:
        kits.write({'purchase_ok': True})
