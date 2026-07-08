from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _post(self, soft=True):
        # Authoritative gate: posting a customer invoice validates the central
        # delivery (via cc_textile_invoice_auto_delivery), so block posting when
        # a central branch order cannot fully reserve its delivery. Runs before
        # super()/auto-delivery so a shortfall rolls the posting back.
        self._cc_textile_check_central_delivery_before_post()
        return super()._post(soft=soft)

    def _cc_textile_check_central_delivery_before_post(self):
        for move in self:
            if move.move_type != "out_invoice":
                continue
            sale_lines = move.line_ids.sale_line_ids
            # No sale link or a pure down-payment invoice validates no delivery.
            if not sale_lines or all(line.is_downpayment for line in sale_lines):
                continue
            sale_lines.order_id._cc_textile_check_central_delivery_reserved()
