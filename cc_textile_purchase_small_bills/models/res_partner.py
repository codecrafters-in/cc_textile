from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ResPartner(models.Model):
    _inherit = "res.partner"

    cc_textile_purchase_small_bill_due_total = fields.Monetary(
        string="CH Payable Outstanding",
        compute="_compute_cc_textile_purchase_small_bill_due",
        compute_sudo=True,
        currency_field="currency_id",
        help="Total remaining amount across the vendor's outstanding purchase small bills.",
    )
    cc_textile_purchase_small_bill_due_count = fields.Integer(
        string="Outstanding Purchase Small Bills",
        compute="_compute_cc_textile_purchase_small_bill_due",
        compute_sudo=True,
        search="_search_cc_textile_purchase_small_bill_due_count",
    )
    cc_textile_has_vendor_statement_due = fields.Boolean(
        string="Has Vendor Statement Due",
        compute="_compute_cc_textile_purchase_small_bill_due",
        compute_sudo=True,
        help="True when the vendor has an open bill balance or an outstanding purchase small bill.",
    )

    # ------------------------------------------------------------------
    # Statement data
    # ------------------------------------------------------------------
    def _cc_textile_purchase_small_bill_statement_domain(self):
        """Domain selecting the partner's open purchase small bills (CH)."""
        self.ensure_one()
        return [
            ("partner_id", "child_of", self.commercial_partner_id.id),
            ("state", "!=", "cancelled"),
            ("remaining_amount", ">", 0),
            # Dues are computed as superuser: keep them to the companies in use.
            ("company_id", "in", self.env.companies.ids),
        ]

    def _cc_textile_outstanding_purchase_small_invoices(self):
        self.ensure_one()
        return self.env["cc.textile.purchase.small.invoice"].search(
            self._cc_textile_purchase_small_bill_statement_domain(),
            order="invoice_date, id",
        )

    def _cc_textile_vendor_statement_open_bills(self):
        """Open vendor bills/refunds (WT) with an amount still due."""
        self.ensure_one()
        return self.env["account.move"].search(
            [
                ("commercial_partner_id", "child_of", self.commercial_partner_id.id),
                ("move_type", "in", ("in_invoice", "in_refund")),
                ("state", "=", "posted"),
                ("payment_state", "in", ("not_paid", "partial")),
            ],
            order="invoice_date, name",
        )

    def _cc_textile_can_use_purchase_small_bills(self):
        return self.env["res.config.settings"]._cc_textile_purchase_small_bills_enabled()

    @api.depends_context("company", "allowed_company_ids")
    def _compute_cc_textile_purchase_small_bill_due(self):
        for partner in self:
            invoices = partner.sudo()._cc_textile_outstanding_purchase_small_invoices()
            partner.cc_textile_purchase_small_bill_due_count = len(invoices)
            partner.cc_textile_purchase_small_bill_due_total = sum(invoices.mapped("remaining_amount"))
            partner.cc_textile_has_vendor_statement_due = bool(invoices) or bool(partner.debit)

    def _search_cc_textile_purchase_small_bill_due_count(self, operator, value):
        """Searchable on whether the partner has outstanding purchase small bills.

        Only comparisons against 0 are meaningful (``> 0`` => has outstanding,
        ``= 0`` => none); that is all the statement menu/filter needs.
        """
        self.env.cr.execute(
            """
            SELECT DISTINCT partner_id
              FROM cc_textile_purchase_small_invoice
             WHERE state != 'cancelled'
               AND remaining_amount > 0
               AND partner_id IS NOT NULL
            """
        )
        partner_ids = [row[0] for row in self.env.cr.fetchall()]
        if operator in ("=", "<=", "<"):
            return [("id", "not in", partner_ids)]
        return [("id", "in", partner_ids)]

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _cc_textile_vendor_statement_report(self):
        return self.env.ref("cc_textile_purchase_small_bills.action_report_vendor_statement")

    def _cc_textile_vendor_statement_action(self, include_bills, include_small_bills):
        """Return the vendor statement report action for these partners with the
        scope carried in the context (so the record ids stay in the download URL)."""
        return self._cc_textile_vendor_statement_report().with_context(
            cc_stmt_include_vendor_bills=include_bills,
            cc_stmt_include_purchase_small_bills=include_small_bills,
        ).report_action(self)

    def action_cc_textile_send_vendor_statement(self):
        """Open the unified vendor statement wizard (Bills / CH / both)."""
        self.ensure_one()
        can_ch = self._cc_textile_can_use_purchase_small_bills()
        has_wt = bool(self._cc_textile_vendor_statement_open_bills())
        has_ch = can_ch and bool(self._cc_textile_outstanding_purchase_small_invoices())
        if not has_wt and not has_ch:
            raise UserError(_("This vendor has nothing outstanding to send."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Send Vendor Statement"),
            "res_model": "cc.textile.purchase.small.bill.statement.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_partner_id": self.id,
                "default_recipient_ids": [(6, 0, self.ids)],
                "default_include_small_bills": has_ch,
            },
        }

    def action_cc_textile_download_vendor_statement(self):
        """Quick download of the full vendor statement (bills + CH if allowed)."""
        self.ensure_one()
        can_ch = self._cc_textile_can_use_purchase_small_bills()
        has_wt = bool(self._cc_textile_vendor_statement_open_bills())
        has_ch = can_ch and bool(self._cc_textile_outstanding_purchase_small_invoices())
        if not has_wt and not has_ch:
            raise UserError(_("This vendor has nothing outstanding to report."))
        return self._cc_textile_vendor_statement_action(True, has_ch)

    def action_cc_textile_print_purchase_small_bill_statement(self):
        """Download a purchase-small-bills-only (CH) statement."""
        self.ensure_one()
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()
        if not self._cc_textile_outstanding_purchase_small_invoices():
            raise UserError(_("This vendor has no outstanding purchase small bills."))
        return self._cc_textile_vendor_statement_action(False, True)
