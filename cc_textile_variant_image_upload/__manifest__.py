{
    "name": "CC Textile Variant Image Mass Upload",
    "summary": "Upload main + extra images to many product variants at once.",
    "description": """
Select several product variants in the Product Variants list, then use
Action > Mass Upload Variant Images to set the same main image and/or add the
same set of extra variant images to all of them in one go — instead of opening
each variant one by one.
    """,
    "version": "19.0.1.0.0",
    "category": "Inventory/Product",
    "author": "CodeCrafters",
    "license": "LGPL-3",
    # website_sale provides product.image and product.product.product_variant_image_ids.
    "depends": ["website_sale"],
    "data": [
        "security/ir.model.access.csv",
        "wizard/variant_image_upload_views.xml",
    ],
    "installable": True,
    "application": False,
}
