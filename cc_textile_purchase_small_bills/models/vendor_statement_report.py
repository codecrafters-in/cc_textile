from odoo import api, models


class ReportVendorStatement(models.AbstractModel):
    _name = "report.cc_textile_purchase_small_bills.report_vendor_statement"
    _description = "Vendor Statement Report"

    @api.model
    def _get_report_values(self, docids, data=None):
        data = data or {}
        ctx = self.env.context
        # When a report_action carries a ``data`` dict the web client builds a
        # data-style download URL that omits the record ids, so ``docids`` arrives
        # empty -> fall back to the active_ids kept in the context.
        if not docids:
            docids = ctx.get("active_ids") or data.get("ids") or []
        # Scope is passed through the context (survives the download round-trip),
        # with the ``data`` dict as a secondary source (direct PDF renders).
        include_bills = ctx.get("cc_stmt_include_vendor_bills", data.get("include_bills", True))
        include_small_bills = ctx.get(
            "cc_stmt_include_purchase_small_bills", data.get("include_small_bills", False)
        )
        # Server-side permission gate: never render the CH section for a user who is
        # not in the Purchase Small Bills group, whatever the request asks.
        # `cc_textile_force_purchase_small_bills` is a trusted server-only context
        # flag that bypasses the per-user group check.
        if include_small_bills and not (
            ctx.get("cc_textile_force_purchase_small_bills")
            or self.env["res.config.settings"]._cc_textile_purchase_small_bills_enabled()
        ):
            include_small_bills = False
        return {
            "doc_ids": docids,
            "doc_model": "res.partner",
            "docs": self.env["res.partner"].browse(docids),
            "include_bills": include_bills,
            "include_small_bills": include_small_bills,
        }
