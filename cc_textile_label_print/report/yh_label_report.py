from odoo import api, models
from odoo.addons.product.report.product_label_report import _prepare_data


class ReportYhLabelBase(models.AbstractModel):
    _name = "report.cc_textile_label_print.yh_label_base"
    _description = "YH Label Report"

    @api.model
    def _get_report_values(self, docids, data):
        values = _prepare_data(self.env, docids, data)
        labels = []
        for product, barcodes_and_quantities in values.get("quantity", {}).items():
            label_values = product._cc_textile_label_values()
            for barcode, quantity in barcodes_and_quantities:
                labels.extend([dict(label_values, barcode=barcode or "")] * int(quantity))
        # Two labels across the roll: one PDF page per row.
        values["label_rows"] = [labels[index:index + 2] for index in range(0, len(labels), 2)]
        return values


class ReportYhLabelQr(models.AbstractModel):
    _name = "report.cc_textile_label_print.report_yh_label_qr"
    _inherit = "report.cc_textile_label_print.yh_label_base"
    _description = "YH QR Label Report"


class ReportYhLabelBarcode(models.AbstractModel):
    _name = "report.cc_textile_label_print.report_yh_label_barcode"
    _inherit = "report.cc_textile_label_print.yh_label_base"
    _description = "YH Barcode Label Report"


class ReportYhLabelQrPrice(models.AbstractModel):
    _name = "report.cc_textile_label_print.report_yh_label_qr_price"
    _inherit = "report.cc_textile_label_print.yh_label_base"
    _description = "YH QR Label with Price Report"


class ReportYhLabelBarcodePrice(models.AbstractModel):
    _name = "report.cc_textile_label_print.report_yh_label_barcode_price"
    _inherit = "report.cc_textile_label_print.yh_label_base"
    _description = "YH Barcode Label with Price Report"
