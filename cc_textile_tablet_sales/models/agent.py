from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount


class CCTextileAgent(models.Model):
    """Read-only tablet RPC surface over the agent-commission models."""

    _inherit = "cc.textile.agent"

    def _cc_textile_tablet_money(self, value):
        return format_amount(self.env, value or 0.0, self.env.company.currency_id)

    @api.model
    def cc_textile_tablet_agent_commissions(self, query="", limit=50):
        """List agents with their outstanding/paid commission totals."""
        domain = [("active", "=", True)]
        query = (query or "").strip()
        if query:
            domain += ["|", ("name", "ilike", query), ("partner_id.phone", "ilike", query)]
        agents = self.search(domain, limit=limit)
        money = self._cc_textile_tablet_money
        return [{
            "id": agent.id,
            "name": agent.name,
            "phone": agent.partner_id.phone or "",
            "default_commission_percent": agent.default_commission_percent,
            "amount_to_pay": agent.amount_to_pay,
            "amount_to_pay_display": money(agent.amount_to_pay),
            "amount_paid": agent.amount_paid,
            "amount_paid_display": money(agent.amount_paid),
            "payout_count": agent.payout_count,
            "line_count": len(agent.commission_line_ids),
        } for agent in agents]

    @api.model
    def cc_textile_tablet_agent_detail(self, agent_id, limit=60):
        """A single agent with recent commission lines and payouts."""
        agent = self.browse(agent_id).exists()
        if not agent:
            raise UserError(_("Agent not found."))
        money = self._cc_textile_tablet_money

        lines = []
        for line in agent.commission_line_ids.sorted(
            key=lambda rec: (rec.source_date or fields.Date.today(), rec.id), reverse=True
        )[:limit]:
            lines.append({
                "id": line.id,
                "partner_name": line.partner_id.display_name,
                "order_name": line.sale_order_id.name or "",
                "product_name": line.product_id.display_name if line.product_id else "",
                "source_type": line.source_type,
                "date": fields.Date.to_string(line.source_date) if line.source_date else "",
                "base_amount_display": money(line.base_amount),
                "commission_percent": line.commission_percent,
                "commission_amount": line.commission_amount,
                "commission_amount_display": money(line.commission_amount),
                "payout_state": "available" if line.payout_status == "none" else line.payout_status,
            })

        payouts = []
        for payout in agent.payout_ids.sorted(
            key=lambda rec: (rec.date or fields.Date.today(), rec.id), reverse=True
        )[:30]:
            payouts.append({
                "id": payout.id,
                "name": payout.name or "",
                "date": fields.Date.to_string(payout.date) if payout.date else "",
                "total_amount_display": money(payout.total_amount),
                "paid_amount_display": money(payout.paid_amount),
                "balance_amount_display": money(payout.balance_amount),
                "state": payout.state,
            })

        return {
            "id": agent.id,
            "name": agent.name,
            "phone": agent.partner_id.phone or "",
            "amount_to_pay_display": money(agent.amount_to_pay),
            "amount_paid_display": money(agent.amount_paid),
            "lines": lines,
            "payouts": payouts,
        }
