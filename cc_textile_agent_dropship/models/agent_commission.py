from odoo import api, models


class CcTextileAgentCommissionLine(models.Model):
    _inherit = "cc.textile.agent.commission.line"

    @api.model
    def _cc_textile_commission_agent_and_partner(self, invoice_line, partner):
        """Resolution for bill-to-agent / ship-to-buyer orders.

        When the sale order names an agent and the bill is raised on a *different*
        party than the buyer (i.e. the agent), the commission goes to the order's
        agent but is scoped by the buyer (the order's pricing partner) — so the
        commission rate uses the buyer's customer type and reporting shows the buyer.
        Every other order falls through to the standard behaviour unchanged.
        """
        order = invoice_line.sale_line_ids[:1].order_id
        if order and order.cc_textile_agent_id:
            pricing_partner = order._cc_textile_pricing_partner()
            if pricing_partner and pricing_partner.commercial_partner_id != partner:
                return order.cc_textile_agent_id, pricing_partner
        return super()._cc_textile_commission_agent_and_partner(invoice_line, partner)

    @api.model
    def _cc_textile_commission_agent_and_partner_for_order(self, order, partner):
        """Order-based twin of the hook above, used by standalone cash bills
        (full cash orders): same bill-to-agent / ship-to-buyer resolution."""
        if order and order.cc_textile_agent_id:
            pricing_partner = order._cc_textile_pricing_partner()
            if pricing_partner and pricing_partner.commercial_partner_id != partner:
                return order.cc_textile_agent_id, pricing_partner
        return super()._cc_textile_commission_agent_and_partner_for_order(order, partner)

    @api.model
    def action_refresh_commission_lines(self):
        result = super().action_refresh_commission_lines()
        # The base refresh only looks at invoices whose billing partner has an agent
        # link. Also re-sync bill-to-agent invoices whose sale order names an agent.
        extra_moves = self.env["account.move"].search([
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("invoice_line_ids.sale_line_ids.order_id.cc_textile_agent_id", "!=", False),
        ])
        if extra_moves:
            self._sync_from_account_moves(extra_moves)
        return result
