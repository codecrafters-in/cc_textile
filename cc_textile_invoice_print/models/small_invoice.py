from odoo import fields, models


class CcTextileSmallInvoice(models.Model):
    _inherit = "cc.textile.small.invoice"

    def _cc_textile_previous_outstanding(self):
        """Customer's open small-bill balance from OTHER small invoices
        (excluding this one) — the older small-bill dues carried forward."""
        self.ensure_one()
        others = self.search([
            ("id", "!=", self.id),
            ("state", "!=", "cancelled"),
            ("remaining_amount", ">", 0),
            ("partner_id", "child_of", self.partner_id.commercial_partner_id.id),
            ("invoice_date", "<=", self.invoice_date or fields.Date.context_today(self)),
        ])
        return sum(others.mapped("remaining_amount"))

    # Ruled-grid capacities for the CH order form (no tax block -> a few more
    # rows than the tax invoice). Tuned so the footer lands at the bottom.
    CC_TEXTILE_ORDER_SLOTS = {"single": 24}

    def _cc_textile_statement_blank_rows(self, line_count):
        return max(0, self.CC_TEXTILE_ORDER_SLOTS["single"] - line_count)
