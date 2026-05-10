{
    'name': 'CC Textile Set Builder',
    'version': '19.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': 'Create textile set combo products from matching component templates.',
    'depends': [
        'sale_mrp',
        'website_sale',
    ],
    'data': [
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'views/cc_textile_set_views.xml',
        'wizard/cc_textile_set_build_wizard_views.xml',
        'views/product_template_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
