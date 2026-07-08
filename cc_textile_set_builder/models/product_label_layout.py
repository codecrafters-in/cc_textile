import json

from odoo import fields, models


class ProductLabelLayout(models.TransientModel):
    _inherit = 'product.label.layout'

    cc_textile_quantity_json = fields.Char(
        help='JSON map {product_id: copies} set by the textile barcode wizard '
             'to print a different number of labels per product.',
    )

    def _prepare_report_data(self):
        xml_id, data = super()._prepare_report_data()
        if self.cc_textile_quantity_json:
            quantity_by_product = json.loads(self.cc_textile_quantity_json)
            data['quantity_by_product'] = {
                int(product_id): int(quantity)
                for product_id, quantity in quantity_by_product.items()
                if int(quantity) > 0
            }
        return xml_id, data
