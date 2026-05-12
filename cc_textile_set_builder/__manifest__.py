{
    'name': 'CC Textile Set Builder',
    'version': '19.0.1.1.0',
    'category': 'Sales/Sales',
    'summary': 'Create textile set combo products from matching component templates.',
    'author': 'CodeCrafters',
    'depends': [
        'sale_mrp',
        'stock',
        'website_sale',
        'website_sale_stock',
    ],
    'data': [
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/product_category_data.xml',
        'views/cc_textile_set_views.xml',
        'views/cc_textile_bundle_views.xml',
        'wizard/cc_textile_set_build_wizard_views.xml',
        'wizard/cc_textile_bundle_build_wizard_views.xml',
        'wizard/cc_textile_set_media_wizard_views.xml',
        'views/product_template_views.xml',
        'views/website_sale_templates.xml',
    ],
    'assets': {
        'web.assets_frontend': [
            'cc_textile_set_builder/static/src/js/textile_set_selector.js',
            'cc_textile_set_builder/static/src/scss/textile_set_selector.scss',
        ],
    },
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
