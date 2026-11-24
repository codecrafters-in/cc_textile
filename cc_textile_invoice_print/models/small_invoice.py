from odoo import fields, models


class CcTextileSmallInvoice(models.Model):
    _inherit = "cc.textile.small.invoice"

    def action_cc_textile_print_ch_order_form(self):
        """Print the CH Order Form straight from the small invoice — the entry
        point for standalone cash bills, which have no customer invoice to
        print from."""
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        return self.env.ref(
            "cc_textile_invoice_print.action_report_ch_order_form"
        ).report_action(self)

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

    def _cc_textile_print_rows(self):
        """Printable rows of the CH order form -- same columns as the tax
        invoice (see ``account.move._cc_textile_print_rows``), using each
        line's ``small_bill_amount`` as its net amount."""
        self.ensure_one()
        Kit = self.env["cc.textile.bundle"]
        rows = []
        for line in self.line_ids:
            row = Kit._cc_textile_doc_row(
                line.product_id, line.quantity, line.small_bill_amount,
                name=(line.name or "").split("\n")[0],
            )
            row.update(product=line.product_id, quantity=line.quantity, uom=line.product_uom_id.name or "")
            rows.append(row)
        return rows

    def _cc_textile_total_pcs(self, rows):
        """Header "Total Set": the typed value, else the pieces on the bill."""
        self.ensure_one()
        typed = self.account_move_id.cc_textile_total_set or self.cc_textile_total_set
        return typed or sum(row["pcs"] for row in rows if row["is_kit"])
