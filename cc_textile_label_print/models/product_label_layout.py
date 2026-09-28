from odoo import fields, models

YH_LABEL_REPORTS = {
    "yh_qr": "cc_textile_label_print.action_report_yh_label_qr",
    "yh_barcode": "cc_textile_label_print.action_report_yh_label_barcode",
    "yh_qr_price": "cc_textile_label_print.action_report_yh_label_qr_price",
    "yh_barcode_price": "cc_textile_label_print.action_report_yh_label_barcode_price",
}


class ProductLabelLayout(models.TransientModel):
    _inherit = "product.label.layout"

    print_format = fields.Selection(
        selection_add=[
            ("yh_qr", "YH QR"),
            ("yh_barcode", "YH Barcode"),
            ("yh_qr_price", "YH QR with price"),
            ("yh_barcode_price", "YH Barcode with price"),
        ],
        ondelete={
            "yh_qr": "set default",
            "yh_barcode": "set default",
            "yh_qr_price": "set default",
            "yh_barcode_price": "set default",
        },
    )

    def _prepare_report_data(self):
        xml_id, data = super()._prepare_report_data()
        if self.print_format not in YH_LABEL_REPORTS:
            return xml_id, data
        if data.get("active_model") == "product.template":
            # YH labels are always per variant: size, barcode and price live there.
            quantity_by_product = {}
            for tmpl_id, quantity in data["quantity_by_product"].items():
                for variant in self.env["product.template"].browse(int(tmpl_id)).product_variant_ids:
                    quantity_by_product[variant.id] = quantity
            data["quantity_by_product"] = quantity_by_product
            data["active_model"] = "product.product"
        return YH_LABEL_REPORTS[self.print_format], data
