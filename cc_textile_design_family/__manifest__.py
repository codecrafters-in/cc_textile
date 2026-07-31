{
    'name': 'CC Textile Design Family',
    'summary': 'Link the same design across colours/sizes and show the siblings on the product page.',
    'version': '19.0.1.0.0',
    'category': 'Website/Website',
    'author': 'CodeCrafters',
    'license': 'LGPL-3',
    'depends': [
        'website_sale',
        # COLOUR_SWATCHES + the swatch and kit-attribute helpers used to auto-fill
        # a member's label and colour dot.
        'cc_textile_set_builder',
        # _cc_textile_is_visible_for_current_website_customer() lives here. It is
        # the same predicate /shop/<product> uses to raise 404, and the sibling
        # row must never link to a page the visitor gets bounced off -- so this
        # is a hard dependency, not a soft one.
        'cc_textile_b2b_product_visibility',
    ],
    'data': [
        'security/ir.model.access.csv',
        'views/product_template_views.xml',
        'views/website_sale_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'cc_textile_design_family/static/src/js/design_family_row.js',
            'cc_textile_design_family/static/src/scss/design_family.scss',
        ],
    },
    'installable': True,
    'application': False,
}
