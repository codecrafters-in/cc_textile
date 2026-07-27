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
        """Printable item rows for the CH order form.

        Mirrors ``account.move._cc_textile_print_rows``: a bundle line is
        printed as a SINGLE row (the bundle itself) carrying a ``set_count`` =
        total member sets (sets per bundle x sold bundle qty); ``quantity``
        stays the bundle qty and Rate is the discounted per-bundle rate. Other
        lines are emitted as-is with no set count. Uses ``small_bill_amount``
        as each line's net amount."""
        self.ensure_one()
        rows = []
        for line in self.line_ids:
            qty = line.quantity
            bundle = line.product_id.product_tmpl_id.cc_textile_bundle_id
            is_bundle = bool(bundle and bundle.kind == "bundle")
            rows.append({
                "product": line.product_id,
                "name": (
                    line.product_id.with_context(display_default_code=False).display_name
                    if is_bundle else line.name
                ),
                "set_count": (bundle._cc_textile_set_count() * qty) if is_bundle else 0,
                "quantity": qty,
                "rate": line.price_unit,
                "disc_rate": (line.small_bill_amount / qty) if qty else 0.0,
                "amount": line.small_bill_amount,
                "uom": line.product_uom_id.name or "",
                "is_bundle": is_bundle,
            })
        return rows
