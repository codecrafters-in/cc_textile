from odoo import _, models
from odoo.exceptions import AccessError


class CcTextileAgent(models.Model):
    _inherit = "cc.textile.agent"

    # ------------------------------------------------------------------
    # Access
    # ------------------------------------------------------------------
    def _cc_textile_ensure_statement_access(self):
        if not self.env.user.has_group("cc_textile_agent_commission.group_agent_commission_enabled"):
            raise AccessError(_("Enable the Agent Commissions access right on your user to use agent statements."))

    # ------------------------------------------------------------------
    # Statement data
    # ------------------------------------------------------------------
    def _cc_textile_statement_customers(self):
        """Billing (commercial) customers whose agent is this agent, by name."""
        self.ensure_one()
        partners = self.env["res.partner"].search([("cc_textile_agent_id", "=", self.id)])
        return partners.commercial_partner_id.filtered(
            lambda partner: partner.cc_textile_agent_id == self
        ).sorted(lambda partner: (partner.name or "").lower())

    def _cc_textile_invoice_last_payment_date(self, move):
        """Latest date anything settled the invoice: payment, credit note, discount entry."""
        dates = [
            partial["aml"].date
            for partial in move._get_all_reconciled_invoice_partials()
            if not partial.get("is_exchange") and partial["aml"].date
        ]
        # Payments matched without a journal entry never create partial reconciles.
        dates += move.matched_payment_ids.filtered(
            lambda payment: not payment.move_id and payment.state in ("in_process", "paid")
        ).mapped("date")
        return max(dates) if dates else False

    def _cc_textile_small_bill_last_payment_date(self, bill):
        dates = bill.payment_ids.filtered(lambda payment: payment.state == "active").mapped("date")
        return max(dates) if dates else False

    def _cc_textile_statement_data(self, include_invoices=True, include_small_bills=False):
        """Pending bills of every customer of this agent.

        Only bills with an amount still due are listed. "Received" is everything that
        settled part of the bill: money plus discount / aadat / hamali / credit notes,
        so Total = Received + Pending.
        """
        self.ensure_one()
        Move = self.env["account.move"]
        SmallInvoice = self.env["cc.textile.small.invoice"]
        empty_totals = {"total": 0.0, "received": 0.0, "pending": 0.0}
        result = {
            "agent": self,
            "currency": self.currency_id or self.env.company.currency_id,
            "customers": [],
            "invoice_totals": dict(empty_totals),
            "small_bill_totals": dict(empty_totals),
            "grand_totals": dict(empty_totals),
            "invoice_count": 0,
            "small_bill_count": 0,
        }
        for partner in self._cc_textile_statement_customers():
            invoices = partner._cc_textile_statement_open_invoices() if include_invoices else Move
            bills = partner._cc_textile_outstanding_small_invoices() if include_small_bills else SmallInvoice
            if not invoices and not bills:
                continue
            invoice_rows = []
            for move in invoices:
                total = move.amount_total_signed
                pending = move.amount_residual_signed
                invoice_rows.append({
                    "number": move.name,
                    "ref": move.ref or "",
                    "date": move.invoice_date,
                    "payment_date": self._cc_textile_invoice_last_payment_date(move),
                    "total": total,
                    "received": total - pending,
                    "pending": pending,
                })
            bill_rows = []
            for bill in bills:
                total = bill.total_amount
                pending = bill.remaining_amount
                bill_rows.append({
                    "number": bill.name,
                    "ref": bill.account_move_id.name or bill.sale_order_id.name or "",
                    "date": bill.invoice_date,
                    "payment_date": self._cc_textile_small_bill_last_payment_date(bill),
                    "total": total,
                    "received": total - pending,
                    "pending": pending,
                })
            customer = {
                "partner": partner,
                "invoices": invoice_rows,
                "small_bills": bill_rows,
                "invoice_totals": {key: sum(row[key] for row in invoice_rows) for key in empty_totals},
                "small_bill_totals": {key: sum(row[key] for row in bill_rows) for key in empty_totals},
            }
            customer["totals"] = {
                key: customer["invoice_totals"][key] + customer["small_bill_totals"][key] for key in empty_totals
            }
            for key in empty_totals:
                result["invoice_totals"][key] += customer["invoice_totals"][key]
                result["small_bill_totals"][key] += customer["small_bill_totals"][key]
                result["grand_totals"][key] += customer["totals"][key]
            result["invoice_count"] += len(invoice_rows)
            result["small_bill_count"] += len(bill_rows)
            result["customers"].append(customer)
        return result

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_cc_textile_agent_statement(self):
        """Open the statement wizard (download / send) for these agents."""
        self._cc_textile_ensure_statement_access()
        return {
            "type": "ir.actions.act_window",
            "name": _("Agent Statement"),
            "res_model": "cc.textile.agent.statement.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_agent_ids": [(6, 0, self.ids)]},
        }
