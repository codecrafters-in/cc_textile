{
    "name": "CC Textile Label Print",
    "summary": "38x38 mm YH QR / YH Barcode product labels with coded per-set prices",
    "version": "19.0.1.0.0",
    "category": "Inventory/Inventory",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "cc_textile_set_builder",
        "cc_textile_customer_type_pricing",
    ],
    "data": [
        "data/customer_type_label_data.xml",
        "report/yh_label_reports.xml",
        "report/yh_label_templates.xml",
        "views/customer_type_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web.report_assets_common": [
            "cc_textile_label_print/static/src/scss/yh_label.scss",
        ],
    },
    "installable": True,
    "application": False,
}
