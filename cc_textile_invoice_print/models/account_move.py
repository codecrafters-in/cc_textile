from odoo import _, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    # ------------------------------------------------------------------
    # Print helpers (used by the textile tax-invoice QWeb template)
    # ------------------------------------------------------------------
    def _cc_textile_sale_orders(self):
        self.ensure_one()
        return self.invoice_line_ids.sale_line_ids.order_id

    def _cc_textile_invoice_agent(self):
        self.ensure_one()
        return self._cc_textile_sale_orders()[:1].cc_textile_agent_id

    def _cc_textile_order_no(self):
        self.ensure_one()
        bill = self.cc_textile_small_invoice_ids.filtered(
            lambda s: s.state in ("confirmed", "done")
        )[:1]
        return bill.name or ""

    def _cc_textile_tax_groups(self):
        """Return [(tax name, amount)] for the invoice's tax lines, in order."""
        self.ensure_one()
        amounts = {}
        order = []
        for line in self.line_ids.filtered(lambda l: l.tax_line_id):
            name = line.tax_line_id.name
            if name not in amounts:
                amounts[name] = 0.0
                order.append(name)
            amounts[name] += abs(line.amount_currency) or abs(line.balance)
        return [(name, amounts[name]) for name in order]

    def _cc_textile_discount_total(self):
        self.ensure_one()
        return sum(
            line.price_unit * line.quantity * (line.discount or 0.0) / 100.0
            for line in self.invoice_line_ids.filtered(lambda l: l.display_type in (False, "product"))
        )

    def _cc_textile_company_bank(self):
        self.ensure_one()
        return self.partner_bank_id or self.company_id.bank_ids[:1]

    # Ruled-grid capacities (in line-rows), tuned so the bottom block lands at
    # the bottom of the (last) page. SINGLE = items that fill a single page
    # (header + items + bottom block); PAGE1 = items on page 1 of a multi-page
    # doc (header, no bottom block); CONT = items on a full continuation page
    # (no header/bottom block); LAST = items on the last page (bottom block, no
    # header).
    CC_TEXTILE_INVOICE_SLOTS = {"single": 18}

    def _cc_textile_statement_blank_rows(self, line_count):
        """Blank ruled rows so a single-page invoice fills down and the bottom
        block lands at the bottom. On multi-page invoices the items flow and the
        bottom block follows on the last page (no blank padding)."""
        return max(0, self.CC_TEXTILE_INVOICE_SLOTS["single"] - line_count)

    def _cc_textile_statement_used_rows(self, lines):
        """Ruled rows the printed item lines visually occupy.

        A description can span several text lines (e.g. a bundle that lists its
        component products), so it consumes more than one ruled row. A 9.5mm
        ruled row fits about two 13px text lines, so each line costs one row per
        two text lines (rounded up). Estimating the height this way keeps the
        blank padding accurate: it stops a tall bundle line from pushing the
        bottom block onto the next page, without over-reserving height and
        leaving a gap below the footer."""
        used = 0
        for line in lines:
            text_lines = (line.name or "").count("\n") + 1
            used += max(1, (text_lines + 1) // 2)
        return used

    def _cc_textile_previous_outstanding(self):
        """Customer's open receivable from OTHER posted invoices (excluding this
        one), i.e. the older balance carried forward onto this invoice."""
        self.ensure_one()
        others = self.search([
            ("move_type", "in", ("out_invoice", "out_refund")),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("commercial_partner_id", "=", self.commercial_partner_id.id),
            ("id", "!=", self.id),
            ("invoice_date", "<=", self.invoice_date or fields.Date.context_today(self)),
        ])
        return sum(others.mapped("amount_residual_signed"))

    # ------------------------------------------------------------------
    # CH (Order Form / Estimate) print button
    # ------------------------------------------------------------------
    def action_cc_textile_print_ch_order_form(self):
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        bills = self.cc_textile_small_invoice_ids.filtered(
            lambda s: s.state in ("confirmed", "done")
        )
        if not bills:
            raise UserError(_("This invoice has no confirmed small bill to print."))
        return self.env.ref(
            "cc_textile_invoice_print.action_report_ch_order_form"
        ).report_action(bills)
