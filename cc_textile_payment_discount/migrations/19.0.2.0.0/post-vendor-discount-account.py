from odoo import SUPERUSER_ID, api

from odoo.addons.cc_textile_payment_discount.hooks import cc_provision_all_companies


def migrate(cr, version):
    """Provision the new vendor discount ("Discount Received / Kasar") account on
    databases where the module was already installed."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    cc_provision_all_companies(env)
