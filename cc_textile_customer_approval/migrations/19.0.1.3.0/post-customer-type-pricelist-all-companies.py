import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Re-apply every customer's type pricelist across all companies.

    ``property_product_pricelist`` stores through the company-dependent
    ``specific_property_product_pricelist``, so customers assigned a type while
    working in one company only ever got their pricelist in that company; orders
    raised from any other company fell back to the default pricelist. Re-running
    the (now company-wide) assignment repairs them.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    partners = env["res.partner"].search([("cc_textile_customer_type_id", "!=", False)])
    if not partners:
        return
    partners._cc_textile_apply_customer_type_pricelist()
    _logger.info(
        "cc_textile_customer_approval: re-applied the customer-type pricelist across "
        "all companies for %s customer(s).",
        len(partners),
    )
