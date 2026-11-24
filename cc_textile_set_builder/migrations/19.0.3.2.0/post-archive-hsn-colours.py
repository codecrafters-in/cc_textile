from odoo import SUPERUSER_ID, api

# Default HSN codes (approved by the client; editable afterwards on the
# product category / bundle template). Only EMPTY codes are ever filled.
CATEGORY_HSN = {
    'kurti': '6211',
    'maternity': '6211',
    'bottom': '6204',
    'coords': '6204',
    'dupatta': '6214',
}
KURTI_TEMPLATE_HSN = '6211'   # "Only Kurti", "Maternity (Feeding) kurti"
SET_TEMPLATE_HSN = '6204'     # "3pcs suit set", "Co-ord Set", "Feeding 3pc Set"


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Kit = env['cc.textile.bundle'].with_context(active_test=False)

    # 1. Kits archived before the archive sync existed still had an active,
    #    published product: take those (and their unused sets) offline now.
    archived = Kit.search([('active', '=', False)])
    if archived:
        archived._cc_textile_sync_active(False)

    # 2. Default HSN on garment categories and bundle templates.
    for category in env['product.category'].search([('cc_textile_hsn_code', '=', False)]):
        code = CATEGORY_HSN.get((category.name or '').strip().lower())
        if code:
            category.cc_textile_hsn_code = code
    for template in env['cc.textile.bundle.template'].with_context(active_test=False).search(
        [('hsn_code', '=', False)]
    ):
        template.hsn_code = (
            KURTI_TEMPLATE_HSN if 'kurti' in (template.name or '').lower() else SET_TEMPLATE_HSN
        )

    # 3. Products without HSN: garments from their category, then kits from
    #    their template (sets first, bundles fall back on their sets).
    #    Colours / size range of every kit are filled at the same time.
    if 'l10n_in_hsn_code' in env['product.template']._fields:
        env['product.template'].with_context(active_test=False).search([
            ('l10n_in_hsn_code', 'in', (False, '')),
            ('categ_id.cc_textile_hsn_code', '!=', False),
        ])._cc_textile_fill_hsn_from_category()
    Kit.search([])._cc_textile_after_kit_change()
