from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    cc_textile_transport_partner_name = fields.Char(
        string='Transport Partner Name',
        copy=False,
        help='Transport partner name typed by the customer during website checkout.',
    )

    def _cc_textile_effective_transport_name(self):
        """Transport name to carry onto the invoice: the typed name, else the
        tablet-picked transport contact's name (soft dependency: the field only
        exists when cc_textile_tablet_sales is installed)."""
        self.ensure_one()
        name = (self.cc_textile_transport_partner_name or "").strip()
        if not name and "cc_textile_transport_id" in self._fields and self.cc_textile_transport_id:
            name = (self.cc_textile_transport_id.name or "").strip()
        return name or False

    @api.onchange('partner_id')
    def _onchange_partner_id_cc_textile_transport_name(self):
        for order in self:
            if order.partner_id and not order.cc_textile_transport_partner_name:
                partner = order.partner_id
                order.cc_textile_transport_partner_name = (
                    partner.cc_textile_transport_partner_name
                    or partner.commercial_partner_id.cc_textile_transport_partner_name
                )

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        name = self._cc_textile_effective_transport_name()
        if name:
            vals['cc_textile_transport_partner_name'] = name
        return vals

    def _create_invoices(self, grouped=False, final=False, date=None):
        moves = super()._create_invoices(grouped=grouped, final=final, date=date)
        # Merging several orders into one invoice keeps only the first order's
        # header vals; backfill the first non-empty transport name. skip-sync:
        # invoice creation must not write back to the orders or the partner.
        for move in moves:
            if move.move_type != 'out_invoice' or move.cc_textile_transport_partner_name:
                continue
            for order in move.line_ids.sale_line_ids.order_id:
                name = order._cc_textile_effective_transport_name()
                if name:
                    move.with_context(cc_textile_skip_transport_sync=True).write(
                        {'cc_textile_transport_partner_name': name}
                    )
                    break
        return moves

    def write(self, vals):
        res = super().write(vals)
        # A tablet-picked transport contact fills the (empty) typed name so the
        # same value flows to the invoice; re-enters write once with the name
        # only, which then refreshes the customer's saved default below.
        if 'cc_textile_transport_id' in self._fields and vals.get('cc_textile_transport_id'):
            for order in self:
                if not order.cc_textile_transport_partner_name and order.cc_textile_transport_id.name:
                    order.cc_textile_transport_partner_name = order.cc_textile_transport_id.name
        # A non-empty name becomes the customer's saved default so future
        # orders prefill it; a blank keeps the previously saved default.
        if vals.get('cc_textile_transport_partner_name'):
            for order in self:
                name = order.cc_textile_transport_partner_name
                commercial = order.partner_id.commercial_partner_id
                if name and commercial and (commercial.cc_textile_transport_partner_name or False) != name:
                    commercial.write({'cc_textile_transport_partner_name': name})
        return res
