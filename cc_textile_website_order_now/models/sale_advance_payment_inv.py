from odoo import models


class SaleAdvancePaymentInv(models.TransientModel):
    _inherit = "sale.advance.payment.inv"

    def _create_invoices(self, sale_orders):
        sale_orders._cc_textile_check_order_now_invoice_allowed()
        return super()._create_invoices(sale_orders)
