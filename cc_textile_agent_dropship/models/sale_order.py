from odoo import api, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _cc_textile_pricing_partner(self):
        """Return the partner whose customer type should drive pricing/commission.

        Normally the ordering Customer (``partner_id``). But when the Customer has no
        customer type (e.g. an agent), fall back to the Delivery partner, then the
        Invoice partner — i.e. the actual buyer.
        """
        self.ensure_one()
        for partner in (self.partner_id, self.partner_shipping_id, self.partner_invoice_id):
            if partner and partner.cc_textile_customer_type_id:
                return partner
        return self.partner_id

    @api.depends("partner_id", "partner_shipping_id", "partner_invoice_id")
    def _compute_pricelist_id(self):
        super()._compute_pricelist_id()
        for order in self:
            if order.state != "draft" or not order.partner_id:
                continue
            # Ordering partner already carries a customer type -> keep the standard
            # result (its own customer-type pricelist). Only agent-style orders, where
            # the Customer has no customer type, fall back to the buyer's pricelist.
            if order.partner_id.cc_textile_customer_type_id:
                continue
            for partner in (order.partner_shipping_id, order.partner_invoice_id):
                pricelist = partner.cc_textile_customer_type_id.pricelist_id
                if pricelist:
                    order.pricelist_id = pricelist
                    break

    @api.onchange("partner_id")
    def _cc_textile_dropship_prefill_agent(self):
        """When the Customer is itself an agent, prefill the order's Agent field."""
        for order in self:
            if order.cc_textile_agent_id or not order.partner_id:
                continue
            partner = order.partner_id
            agent = self.env["cc.textile.agent"].search(
                [("partner_id", "in", (partner | partner.commercial_partner_id).ids)],
                limit=1,
            )
            if agent:
                order.cc_textile_agent_id = agent
