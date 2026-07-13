from odoo import models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def write(self, vals):
        res = super().write(vals)
        if (
            'cc_textile_transport_partner_name' in vals
            and not self.env.context.get('cc_textile_skip_transport_sync')
        ):
            self._cc_textile_sync_transport_partner_name()
        return res

    def _cc_textile_sync_transport_partner_name(self):
        """Editing the name on an invoice realigns that invoice's sale orders
        (blank included) and, when non-empty, the customer's saved default used
        to prefill future orders. Only this invoice's chain is touched."""
        for move in self:
            if move.move_type != 'out_invoice':
                continue
            name = move.cc_textile_transport_partner_name or False
            orders = move.line_ids.sale_line_ids.order_id.filtered(
                lambda order: (order.cc_textile_transport_partner_name or False) != name
            )
            if orders:
                orders.write({'cc_textile_transport_partner_name': name})
            if name:
                commercial = move.partner_id.commercial_partner_id
                if commercial and (commercial.cc_textile_transport_partner_name or False) != name:
                    commercial.write({'cc_textile_transport_partner_name': name})
