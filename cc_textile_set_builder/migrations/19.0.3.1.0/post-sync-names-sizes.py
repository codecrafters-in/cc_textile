from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Heal names renamed in one language only, then fill ``size_names``.

    Builder renames used to write the product name in the user's language
    (en_IN) only, so the website (en_US) kept the old name. Only products
    whose languages DISAGREE are touched; each gets one name everywhere:
    the kit's own name when it is one of the values (kits), else the
    non-en_US value (the last rename).
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    langs = [code for code, _label in env['res.lang'].get_installed()]
    kits = env['cc.textile.bundle'].with_context(active_test=False).search([
        ('product_tmpl_id', '!=', False),
    ])
    kit_name_by_template = {kit.product_tmpl_id.id: kit.name for kit in kits}
    template_ids = list(kit_name_by_template) + kits.filtered(
        lambda k: k.kind == 'set'
    ).line_ids.product_id.product_tmpl_id.ids
    if template_ids:
        cr.execute("""
            SELECT id, name FROM product_template
             WHERE id = ANY(%s)
               AND (SELECT count(DISTINCT value) FROM jsonb_each_text(name)) > 1
        """, [template_ids])
        for template_id, names in cr.fetchall():
            kit_name = kit_name_by_template.get(template_id)
            if kit_name in names.values():
                name = kit_name
            else:
                others = [value for code, value in sorted(names.items()) if code != 'en_US']
                if not others:
                    continue
                name = others[0]
            env['product.template'].browse(template_id).update_field_translations(
                'name', dict.fromkeys(langs, name)
            )

    kits._cc_textile_after_kit_change()
