from odoo import api, models


class ReportAgentStatement(models.AbstractModel):
    _name = "report.cc_textile_agent_statement.report_agent_statement"
    _description = "Agent Outstanding Statement Report"

    @api.model
    def _get_report_values(self, docids, data=None):
        data = data or {}
        ctx = self.env.context
        # Same pattern as the customer statement: a report_action carrying context
        # can arrive without docids, so fall back to active_ids.
        if not docids:
            docids = ctx.get("active_ids") or data.get("ids") or []
        agents = self.env["cc.textile.agent"].browse(docids)
        agents._cc_textile_ensure_statement_access()
        include_invoices = ctx.get("cc_agent_stmt_include_invoices", data.get("include_invoices", True))
        include_small_bills = ctx.get("cc_agent_stmt_include_small_bills", data.get("include_small_bills", False))
        min_days = ctx.get("cc_agent_stmt_min_days", data.get("min_days", 0)) or 0
        max_days = ctx.get("cc_agent_stmt_max_days", data.get("max_days", 0)) or 0
        # Never render the small bill (CH) section for a user outside the Small Bills group.
        if include_small_bills and not self.env["res.config.settings"]._cc_textile_small_bills_enabled():
            include_small_bills = False
        return {
            "doc_ids": docids,
            "doc_model": "cc.textile.agent",
            "docs": agents,
            "include_invoices": include_invoices,
            "include_small_bills": include_small_bills,
            "min_days": min_days,
            "max_days": max_days,
            "statements": {
                agent.id: agent._cc_textile_statement_data(include_invoices, include_small_bills, min_days, max_days)
                for agent in agents
            },
        }
