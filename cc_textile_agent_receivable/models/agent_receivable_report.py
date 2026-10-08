from odoo import models
from odoo.tools import SQL

AGENT_GROUPBY = "cc_agent_id"
# The agent lives on the customer (commercial partner); journal items reach it through this path.
AGENT_PATH = "partner_id.commercial_partner_id.cc_textile_agent_id"


class CcTextileAgentReceivableReportHandler(models.AbstractModel):
    """CH Receivable with an extra Agent level.

    A copy of the CH Receivable handler (``_inherit`` with a new ``_name``), so the
    original report keeps running on its own, untouched handler. Amounts and ageing
    come from the same per-customer query; the agent level only adds customers up.
    """

    _name = "cc.textile.agent.receivable.report.handler"
    _inherit = "cc.textile.small.bill.receivable.report.handler"
    _description = "CH Receivable by Agent Custom Handler"

    def _get_custom_groupby_map(self):
        def domain_builder(agent_id):
            return [(AGENT_PATH, "=", int(agent_id) if agent_id else False)]

        def label_builder(grouping_keys):
            agents = self.env["cc.textile.agent"].with_context(active_test=False).browse(
                [key for key in grouping_keys if key]
            )
            names = {
                agent.id: agent.name or agent.partner_id.display_name
                for agent in agents.sorted(lambda agent: (agent.name or agent.partner_id.display_name or "").lower())
            }
            if None in grouping_keys:
                names[None] = self.env._("No agent")
            return names

        return {
            **super()._get_custom_groupby_map(),
            AGENT_GROUPBY: {
                "model": "cc.textile.agent",
                "domain_builder": domain_builder,
                "label_builder": label_builder,
            },
        }

    def _small_bill_receivable_engine_common(self, options, current_groupby, next_groupby, offset=0, limit=None):
        if current_groupby != AGENT_GROUPBY:
            return super()._small_bill_receivable_engine_common(
                options, current_groupby, next_groupby, offset=offset, limit=limit
            )
        report = self.env["account.report"].browse(options["report_id"])
        report._check_groupby_fields((next_groupby.split(",") if next_groupby else []) + [current_groupby])

        partner_rows = self._get_small_bill_receivable_rows(report, options, "partner_id")
        partners = self.env["res.partner"].browse([row["grouping_key"] for row in partner_rows if row["grouping_key"]])
        agent_by_partner = {partner.id: partner.commercial_partner_id.cc_textile_agent_id.id or None for partner in partners}
        rows_by_agent = {}
        for row in partner_rows:
            rows_by_agent.setdefault(agent_by_partner.get(row["grouping_key"]), []).append(row)
        return [
            (agent_id, self._build_result_dict(rows, current_groupby=AGENT_GROUPBY))
            for agent_id, rows in rows_by_agent.items()
        ]

    def _get_small_invoice_conditions(self, report, options):
        """Journal items follow the agent domain natively; small bills need it in SQL."""
        conditions = [super()._get_small_invoice_conditions(report, options)]
        for leaf in options.get("forced_domain", []):
            if isinstance(leaf, (list, tuple)) and len(leaf) == 3 and leaf[0] == AGENT_PATH and leaf[1] == "=":
                agent_match = SQL("= %s", leaf[2]) if leaf[2] else SQL("IS NULL")
                conditions.append(SQL(
                    """
                    AND small_invoice.partner_id IN (
                        SELECT partner.id
                          FROM res_partner partner
                          JOIN res_partner commercial ON commercial.id = partner.commercial_partner_id
                         WHERE commercial.cc_textile_agent_id %s
                    )
                    """,
                    agent_match,
                ))
        return SQL(" ").join(conditions)

    def _custom_unfold_all_batch_data_generator(self, report, options, lines_to_expand_by_function):
        # The parent's batch is keyed for partner > bill only; let each level compute itself.
        return None
