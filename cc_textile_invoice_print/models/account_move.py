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

    def _cc_textile_print_rows(self):
        """Printable item rows for the tax invoice.

        A bundle line is printed as a SINGLE row (the bundle itself), carrying a
        ``set_count`` = total member sets it contains (sets per bundle x sold
        bundle qty). ``quantity`` stays the bundle quantity and Rate is the
        discounted per-bundle rate. Every other line is emitted as-is with no
        set count. The ``kind`` check is required because member-set kit
        products also carry ``cc_textile_bundle_id`` (pointing at their own
        ``kind='set'`` record)."""
        self.ensure_one()
        rows = []
        lines = self.invoice_line_ids.filtered(
            lambda l: l.display_type in (False, "product")
        )
        for line in lines:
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
                "disc_rate": (line.price_subtotal / qty) if qty else 0.0,
                "amount": line.price_subtotal,
                "uom": line.product_uom_id.name or "",
                "is_bundle": is_bundle,
            })
        return rows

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
