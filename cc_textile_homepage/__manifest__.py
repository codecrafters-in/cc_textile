{
    "name": "CC Textile Homepage",
    "summary": "Editable Myntra-style textile homepage snippets",
    "version": "19.0.1.0.0",
    "category": "Website/Website",
    "license": "LGPL-3",
    "author": "CodeCrafters",
    "website": "https://www.codecrafters.in",
    "depends": [
        "website_sale",
        "cc_textile_set_builder",
        "cc_textile_b2b_product_visibility",
    ],
    "data": [
        "views/homepage_snippets.xml",
        "views/snippets.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "cc_textile_homepage/static/src/scss/homepage.scss",
        ],
    },
    "installable": True,
    "application": False,
}
