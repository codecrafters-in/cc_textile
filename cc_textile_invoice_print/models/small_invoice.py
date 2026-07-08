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

    def _cc_textile_print_rows(self):
        """Printable item rows for the CH order form.

        Mirrors ``account.move._cc_textile_print_rows``: a bundle line expands
        into one row per member set (set price as Rate, the line's billed net
        amount distributed as Disc. Rate / Amount); other lines are emitted
        as-is. Uses ``small_bill_amount`` as each line's net amount."""
        self.ensure_one()
        rows = []
        for line in self.line_ids:
            bundle = line.product_id.product_tmpl_id.cc_textile_bundle_id
            if bundle and bundle.kind == "bundle":
                rows += bundle._cc_textile_sold_set_rows(
                    line.quantity, line.small_bill_amount
                )
            else:
                qty = line.quantity
                rows.append({
                    "product": line.product_id,
                    "name": line.name,
                    "quantity": qty,
                    "rate": line.price_unit,
                    "disc_rate": (line.small_bill_amount / qty) if qty else 0.0,
                    "amount": line.small_bill_amount,
                    "uom": line.product_uom_id.name or "",
                })
        return rows
