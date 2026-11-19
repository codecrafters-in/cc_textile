from odoo import SUPERUSER_ID, api

from odoo.addons.cc_textile_set_builder.models.cc_textile_bundle import (
    cc_textile_extract_design_no,
)


def migrate(cr, version):
    """Backfill ``design_no`` from kit names and refresh ``price_per_set``."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    bundles = env['cc.textile.bundle'].with_context(active_test=False).search([])
    for bundle in bundles.filtered(lambda b: not b.design_no):
        design_no = cc_textile_extract_design_no(bundle.name)
        if design_no:
            bundle.design_no = design_no
    bundles._compute_price_per_set()
    bundles.flush_recordset(['price_per_set'])
