import base64
import io
import os
import subprocess
import tempfile

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command, Domain
from odoo.tools import float_is_zero, format_amount
from odoo.tools.pdf import merge_pdf


class SaleOrder(models.Model):
    """Extend the tablet sales RPC surface with the post-confirmation flow:

    invoicing (create + post, which auto-validates the delivery through
    ``cc_textile_invoice_auto_delivery``), payment registration, hard delete,
    an "approval sales" search filter, and small-bill management. Everything
    returns the standard tablet order payload so the mobile screen refreshes
    from a single shape.
    """

    _inherit = "sale.order"

    # Single lifecycle stage, stored so list filters are accurate and fast.
    cc_textile_tablet_pay_stage = fields.Selection(
        [
            ("quotation", "Quotation"),
            ("approval", "Approval"),
            ("confirmed", "Confirmed"),
            ("to_invoice", "To invoice"),
            ("unpaid", "Unpaid"),
            ("partial", "Partial"),
            ("in_payment", "In payment"),
            ("paid", "Paid"),
            ("cancel", "Cancelled"),
        ],
        compute="_compute_cc_textile_tablet_pay_stage",
        store=True,
        string="Tablet Stage",
    )

    @api.depends(
        "state",
        "invoice_status",
        "invoice_ids.payment_state",
        "invoice_ids.state",
        "invoice_ids.move_type",
        "cc_textile_order_now_requires_approval",
        "cc_textile_order_now_approval_state",
        "cc_textile_full_cash",
        "cc_textile_small_invoice_ids.state",
        "cc_textile_small_invoice_ids.payment_state",
        "cc_textile_small_invoice_ids.account_move_id",
    )
    def _compute_cc_textile_tablet_pay_stage(self):
        for order in self:
            order.cc_textile_tablet_pay_stage = order._cc_textile_tablet_stage()

    # ── payload extension ────────────────────────────────────────────────────
    def _cc_textile_tablet_payload(self):
        payload = super()._cc_textile_tablet_payload()
        invoice = self._cc_textile_tablet_primary_invoice()
        delivery = self._cc_textile_tablet_primary_delivery()
        payload.update({
            "invoice_status": self.invoice_status,
            "invoice": self._cc_textile_tablet_invoice_payload(invoice) if invoice else False,
            "delivery": self._cc_textile_tablet_delivery_payload(delivery) if delivery else False,
            "can_invoice": self.state in ("sale", "done") and self.invoice_status == "to invoice",
            "can_pay": bool(invoice) and invoice.state == "posted" and invoice.payment_state in ("not_paid", "partial"),
            "can_delete": self.state in ("draft", "sent", "cancel"),
            # context for the WhatsApp message template
            "date_order": self.date_order.strftime("%d-%m-%Y") if self.date_order else "",
            "company_name": self.company_id.name,
            **self._cc_textile_tablet_small_bill_payload(),
        })
        return payload

    def _cc_textile_tablet_primary_invoice(self):
        """Latest non-cancelled customer invoice (posted preferred)."""
        self.ensure_one()
        invoices = self.invoice_ids.filtered(
            lambda move: move.move_type == "out_invoice" and move.state != "cancel"
        )
        posted = invoices.filtered(lambda move: move.state == "posted")
        candidates = posted or invoices
        return candidates.sorted("id")[-1:]

    def _cc_textile_tablet_invoice_payload(self, invoice):
        amount_total = invoice.amount_total
        residual = invoice.amount_residual
        paid = amount_total - residual
        payment_state = invoice.payment_state or ""
        attachments = invoice.cc_textile_whatsapp_attachment_ids
        return {
            "id": invoice.id,
            "name": invoice.name or _("Draft Invoice"),
            "state": invoice.state,
            "state_label": dict(invoice._fields["state"].selection).get(invoice.state, invoice.state),
            "payment_state": payment_state,
            "payment_state_label": dict(invoice._fields["payment_state"].selection).get(payment_state, payment_state),
            "amount_total": amount_total,
            "amount_residual": residual,
            "amount_paid": paid,
            "amount_total_display": format_amount(self.env, amount_total, invoice.currency_id),
            "amount_residual_display": format_amount(self.env, residual, invoice.currency_id),
            "amount_paid_display": format_amount(self.env, paid, invoice.currency_id),
            # dispatch / logistics captured at invoicing
            "lr_no": invoice.cc_textile_lr_no or "",
            "transport_partner_name": invoice.cc_textile_transport_partner_name or "",
            "package_count": invoice.cc_textile_package_count or 0,
            "total_set": invoice.cc_textile_total_set or 0,
            "attachments": [
                {"id": a.id, "name": a.name, "mimetype": a.mimetype or "", "url": self._cc_textile_tablet_attachment_url(a)}
                for a in attachments
            ],
            "can_cancel": invoice.state == "posted" and invoice.payment_state in ("not_paid", False),
            "can_add_docs": invoice.state != "cancel",
        }

    def _cc_textile_tablet_attachment_url(self, attachment):
        """Public, login-free URL the customer can open (reuses the WhatsApp media route)."""
        return self.env["cc.wp.reports"]._attachment_public_url(attachment)

    def _cc_textile_tablet_portal_url(self, record):
        """Token-bearing portal preview URL the customer can open without login."""
        record = record.sudo()
        record._portal_ensure_token()
        url = record.get_base_url() + (record.get_portal_url() or "")
        if record.access_token and "access_token=" not in url:
            url += ("&" if "?" in url else "?") + "access_token=" + record.access_token
        return url

    def _cc_textile_tablet_primary_delivery(self):
        """Latest non-cancelled outgoing delivery for the order."""
        self.ensure_one()
        pickings = self.picking_ids.filtered(
            lambda picking: picking.picking_type_code == "outgoing" and picking.state != "cancel"
        )
        return pickings.sorted("id")[-1:]

    def _cc_textile_tablet_delivery_payload(self, picking):
        return {
            "id": picking.id,
            "name": picking.name,
            "state": picking.state,
            "state_label": dict(picking._fields["state"].selection).get(picking.state, picking.state),
        }

    # ── single lifecycle "stage" (collapses state + payment for the row) ─────
    def _cc_textile_tablet_stage(self, invoice=None):
        """One chip per order row: state and main-invoice payment combined."""
        self.ensure_one()
        if self.state == "cancel":
            return "cancel"
        if self.state in ("draft", "sent"):
            if self.cc_textile_order_now_requires_approval and self.cc_textile_order_now_approval_state == "pending":
                return "approval"
            return "quotation"
        if self.cc_textile_full_cash:
            # Full cash orders never get an invoice: the cash bill drives the
            # stage so the tablet chips (to invoice/unpaid/partial/paid) keep
            # their meaning.
            cash_invoice = self._cc_textile_standalone_small_invoices()[:1]
            if not cash_invoice:
                return "to_invoice"
            if cash_invoice.payment_state == "paid":
                return "paid"
            if cash_invoice.payment_state == "partial":
                return "partial"
            return "unpaid"
        if invoice is None:
            invoice = self._cc_textile_tablet_primary_invoice()
        if not invoice:
            return "to_invoice" if self.invoice_status == "to invoice" else "confirmed"
        payment_state = invoice.payment_state
        if payment_state in ("paid", "reversed"):
            return "paid"
        if payment_state == "in_payment":
            return "in_payment"
        if payment_state == "partial":
            return "partial"
        return "unpaid"

    # ── list summary: one stage + minimal payment hints ──────────────────────
    def _cc_textile_tablet_order_summary(self, order):
        summary = super()._cc_textile_tablet_order_summary(order)
        invoice = order._cc_textile_tablet_primary_invoice()
        summary.update({
            "stage": order.cc_textile_tablet_pay_stage,
            "invoice_status": order.invoice_status,
            "payment_state": (invoice.payment_state if invoice else False) or False,
            "has_invoice": bool(invoice),
            "full_cash": order.cc_textile_full_cash,
        })
        return summary

    # ── filters (driven by the stored stage so they stay accurate) + KPIs ─────
    @api.model
    def _cc_textile_tablet_approval_domain(self):
        # Only quotations awaiting approval — once invoiced/cancelled the stage
        # has moved on, so they never appear here.
        return Domain("cc_textile_tablet_pay_stage", "=", "approval")

    @api.model
    def _cc_textile_tablet_unpaid_domain(self):
        # Money still due on the main invoice: not invoiced yet, or invoiced and
        # not (fully) paid. Excludes 'in payment' and 'paid'.
        return Domain("cc_textile_tablet_pay_stage", "in", ["to_invoice", "unpaid", "partial"])

    @api.model
    def _cc_textile_tablet_small_bill_due_domain(self):
        """Orders with a confirmed small bill invoice still owing money."""
        due = self.env["cc.textile.small.invoice"].search([
            ("state", "=", "confirmed"),
            ("payment_state", "in", ["not_paid", "partial"]),
        ])
        return Domain("id", "in", due.sale_order_id.ids)

    @api.model
    def _cc_textile_tablet_custom_filter_domain(self, status_filter):
        return {
            "approval": self._cc_textile_tablet_approval_domain,
            "unpaid": self._cc_textile_tablet_unpaid_domain,
            "small_bill_due": self._cc_textile_tablet_small_bill_due_domain,
            "in_payment": lambda: Domain("cc_textile_tablet_pay_stage", "=", "in_payment"),
            "paid": lambda: Domain("cc_textile_tablet_pay_stage", "=", "paid"),
            "to_invoice": lambda: Domain("cc_textile_tablet_pay_stage", "=", "to_invoice"),
        }.get(status_filter)

    @api.model
    def cc_textile_tablet_search_orders(self, query="", status_filter=False, limit=25, offset=0):
        builder = self._cc_textile_tablet_custom_filter_domain(status_filter)
        if builder is None:
            return super().cc_textile_tablet_search_orders(query, status_filter, limit, offset)
        base_domain = builder()
        query = (query or "").strip()
        if query:
            base_domain &= Domain.OR([
                Domain("name", "ilike", query),
                Domain("partner_id.name", "ilike", query),
            ])
        limit = int(limit)
        offset = int(offset)
        orders = self.search(base_domain, order="date_order desc", limit=limit + 1, offset=offset)
        has_more = len(orders) > limit
        visible_orders = orders[:limit]
        return {
            "orders": [self._cc_textile_tablet_order_summary(order) for order in visible_orders],
            "has_more": has_more,
            "offset": offset,
        }

    @api.model
    def cc_textile_tablet_get_order_kpis(self):
        kpis = super().cc_textile_tablet_get_order_kpis()
        kpis["approval"] = self.search_count(self._cc_textile_tablet_approval_domain())
        kpis["unpaid"] = self.search_count(self._cc_textile_tablet_unpaid_domain())
        kpis["small_bill_due"] = self.search_count(self._cc_textile_tablet_small_bill_due_domain())
        kpis["in_payment"] = self.search_count(Domain("cc_textile_tablet_pay_stage", "=", "in_payment"))
        kpis["paid"] = self.search_count(Domain("cc_textile_tablet_pay_stage", "=", "paid"))
        return kpis

    # ── invoicing ────────────────────────────────────────────────────────────
    @api.model
    def cc_textile_tablet_create_invoice(
        self,
        order_id,
        lr_no=None,
        package_count=0,
        total_set=0,
        attachments=None,
    ):
        """Create + post the customer invoice for a confirmed order.

        Captures the dispatch details (LR No, packages / total set; the LR No
        is required for cash bills only) and any dispatch PDFs, which are stored in the "WhatsApp
        Documents" field so they merge with the invoice. The transport partner
        name flows automatically from the sale order. Posting runs
        ``cc_textile_invoice_auto_delivery``'s ``_post`` hook, which auto-validates
        the linked delivery (an invoice without LR No is flagged LR Missing).
        """
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The sales order was not found."))
        if order.state not in ("sale", "done"):
            raise UserError(_("Confirm the order before creating an invoice."))
        if order.cc_textile_full_cash:
            # Full cash orders never get an account invoice: the same tablet
            # action issues the cash bill instead (small bill + standalone
            # small invoice + delivery validation).
            transport_name = False
            if hasattr(order, "_cc_textile_effective_transport_name"):
                transport_name = order._cc_textile_effective_transport_name()
            cash_invoice = order._cc_textile_create_cash_bill(
                lr_no=lr_no,
                transport_partner_name=transport_name,
                package_count=package_count,
                total_set=total_set,
            )
            self._cc_textile_tablet_attach_cash_whatsapp_docs(cash_invoice, attachments)
            return order._cc_textile_tablet_payload()
        if order.invoice_status != "to invoice":
            raise UserError(_("This order has nothing left to invoice."))
        moves = order._create_invoices(final=True)
        if not moves:
            raise UserError(_("No invoice could be created for this order."))
        vals = {}
        lr_no = (lr_no or "").strip()
        if lr_no:
            vals["cc_textile_lr_no"] = lr_no
        if package_count:
            vals["cc_textile_package_count"] = int(package_count)
        if total_set:
            vals["cc_textile_total_set"] = int(total_set)
        if vals:
            moves.write(vals)
        moves.action_post()
        self._cc_textile_tablet_attach_whatsapp_docs(moves[:1], attachments)
        return order._cc_textile_tablet_payload()

    def _cc_textile_tablet_attach_whatsapp_docs(self, invoice, attachments):
        """Store the given PDF docs in the invoice's WhatsApp Documents field."""
        if not invoice or not attachments:
            return
        att_ids = []
        for doc in attachments:
            if not doc or not doc.get("data"):
                continue
            att = self.env["ir.attachment"].create({
                "name": doc.get("name") or "document.pdf",
                "type": "binary",
                "datas": doc["data"],
                "mimetype": "application/pdf",
                "res_model": "account.move",
                "res_id": invoice.id,
            })
            att_ids.append(att.id)
        if att_ids:
            invoice.cc_textile_whatsapp_attachment_ids = [(4, aid) for aid in att_ids]

    def _cc_textile_tablet_attach_cash_whatsapp_docs(self, cash_invoice, attachments):
        """Store the given PDF docs in the cash bill's WhatsApp Documents field."""
        if not cash_invoice or not attachments:
            return
        att_ids = []
        for doc in attachments:
            if not doc or not doc.get("data"):
                continue
            att = self.env["ir.attachment"].create({
                "name": doc.get("name") or "document.pdf",
                "type": "binary",
                "datas": doc["data"],
                "mimetype": "application/pdf",
                "res_model": "cc.textile.small.invoice",
                "res_id": cash_invoice.id,
            })
            att_ids.append(att.id)
        if att_ids:
            cash_invoice.cc_textile_whatsapp_attachment_ids = [(4, aid) for aid in att_ids]

    @api.model
    def cc_textile_tablet_add_invoice_documents(self, order_id, attachments):
        """Append more dispatch PDFs to the order's invoice (or cash bill) after creation."""
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The sales order was not found."))
        if order.cc_textile_full_cash:
            cash_invoice = order._cc_textile_standalone_small_invoices()[:1]
            if not cash_invoice:
                raise UserError(_("Create the cash bill before adding documents."))
            self._cc_textile_tablet_attach_cash_whatsapp_docs(cash_invoice, attachments)
            return order._cc_textile_tablet_payload()
        invoice = order._cc_textile_tablet_primary_invoice()
        if not invoice:
            raise UserError(_("Create an invoice before adding documents."))
        self._cc_textile_tablet_attach_whatsapp_docs(invoice, attachments)
        return order._cc_textile_tablet_payload()

    def _cc_textile_tablet_merged_invoice_pdf(self, invoice):
        """Invoice report merged with its WhatsApp Documents — returns bytes."""
        invoice_pdf, _dummy = self.env["ir.actions.report"]._render_qweb_pdf(
            "account.account_invoices", invoice.ids,
        )
        pdfs = [invoice_pdf]
        for att in invoice.cc_textile_whatsapp_attachment_ids:
            if att.mimetype == "application/pdf" and att.raw:
                pdfs.append(att.raw)
        return merge_pdf(pdfs) if len(pdfs) > 1 else invoice_pdf

    def _cc_textile_tablet_pdf_to_png(self, pdf_bytes):
        """Render a PDF to a single tall PNG (pages stacked) so WhatsApp shows it
        inline with a caption. Uses poppler's pdftoppm + Pillow."""
        from PIL import Image  # Pillow is a hard Odoo dependency
        with tempfile.TemporaryDirectory() as folder:
            pdf_path = os.path.join(folder, "doc.pdf")
            with open(pdf_path, "wb") as handle:
                handle.write(pdf_bytes)
            try:
                subprocess.run(
                    ["pdftoppm", "-png", "-r", "150", pdf_path, os.path.join(folder, "page")],
                    check=True, capture_output=True, timeout=60,
                )
            except (FileNotFoundError, subprocess.SubprocessError) as err:
                raise UserError(_("Could not render the document as an image: %s", err))
            pages = sorted(f for f in os.listdir(folder) if f.endswith(".png"))
            if not pages:
                raise UserError(_("Could not render the document as an image."))
            images = [Image.open(os.path.join(folder, name)).convert("RGB") for name in pages]
            if len(images) == 1:
                canvas = images[0]
            else:
                width = max(img.width for img in images)
                canvas = Image.new("RGB", (width, sum(img.height for img in images)), "white")
                offset = 0
                for img in images:
                    canvas.paste(img, (0, offset))
                    offset += img.height
            buffer = io.BytesIO()
            canvas.save(buffer, format="PNG")
            return buffer.getvalue()

    @api.model
    def cc_textile_tablet_get_report(self, order_id, kind="sale_order", as_image=False):
        """Render a report for the tablet to share/save.

        kind='sale_order' -> the order; kind='invoice' -> the invoice merged with
        its WhatsApp Documents. as_image=True returns a PNG (WhatsApp keeps the
        caption on images, unlike PDFs); otherwise a PDF."""
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The sales order was not found."))
        if kind == "invoice" and order.cc_textile_full_cash:
            cash_invoice = order._cc_textile_standalone_small_invoices()[:1]
            if not cash_invoice:
                raise UserError(_("There is no cash bill to share yet."))
            pdf = cash_invoice._cc_textile_cash_merged_pdf()
            base = cash_invoice.name or "cash-bill"
        elif kind == "invoice":
            invoice = order._cc_textile_tablet_primary_invoice()
            if not invoice:
                raise UserError(_("There is no invoice to share yet."))
            pdf = order._cc_textile_tablet_merged_invoice_pdf(invoice)
            base = invoice.name or "invoice"
        else:
            pdf, _content_type = self.env["ir.actions.report"]._render_qweb_pdf(
                "sale.action_report_saleorder", order.ids,
            )
            base = order.name or "order"
        base = base.replace("/", "-")
        if as_image:
            png = order._cc_textile_tablet_pdf_to_png(pdf)
            return {"filename": "%s.png" % base, "mimetype": "image/png", "data": base64.b64encode(png).decode()}
        return {"filename": "%s.pdf" % base, "mimetype": "application/pdf", "data": base64.b64encode(pdf).decode()}

    @api.model
    def cc_textile_tablet_get_share_links(self, order_id):
        """Login-free links to share on WhatsApp: the order preview, and (when
        invoiced) the invoice preview + each uploaded dispatch document."""
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The sales order was not found."))
        if order.cc_textile_full_cash:
            cash_invoice = order._cc_textile_standalone_small_invoices()[:1]
            return {
                "order_url": order._cc_textile_tablet_portal_url(order),
                "invoice_url": False,  # cash bills have no portal page
                "documents": [
                    {"name": a.name, "url": order._cc_textile_tablet_attachment_url(a)}
                    for a in (cash_invoice.cc_textile_whatsapp_attachment_ids if cash_invoice else [])
                ],
            }
        invoice = order._cc_textile_tablet_primary_invoice()
        return {
            "order_url": order._cc_textile_tablet_portal_url(order),
            "invoice_url": order._cc_textile_tablet_portal_url(invoice) if invoice else False,
            "documents": [
                {"name": a.name, "url": order._cc_textile_tablet_attachment_url(a)}
                for a in (invoice.cc_textile_whatsapp_attachment_ids if invoice else [])
            ],
        }

    @api.model
    def cc_textile_tablet_get_attachment(self, attachment_id):
        """Return a stored attachment as base64 for download/share."""
        att = self.env["ir.attachment"].browse(attachment_id).exists()
        if not att:
            raise UserError(_("Attachment not found."))
        return {
            "name": att.name,
            "mimetype": att.mimetype or "application/octet-stream",
            "data": att.datas or "",
        }

    @api.model
    def cc_textile_tablet_cancel_invoice(self, order_id):
        """Cancel the order's invoice so amounts can be edited and re-invoiced.

        For full cash orders this cancels the small bill (which also cancels
        its cash invoice) — same manager/payment guards as the desktop flow."""
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The sales order was not found."))
        if order.cc_textile_full_cash:
            bill = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
            if not bill:
                raise UserError(_("There is no cash bill to cancel."))
            bill._action_cancel_confirmed()
            return order._cc_textile_tablet_payload()
        invoice = order._cc_textile_tablet_primary_invoice()
        if not invoice:
            raise UserError(_("There is no invoice to cancel."))
        if invoice.payment_state not in ("not_paid", False):
            raise UserError(_("Remove the payments before cancelling this invoice."))
        invoice.button_cancel()
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_register_payment(self, order_id, amount=None, date=None, reference=""):
        """Register a payment on the order's main invoice. Only date + reference
        are captured; the journal is chosen automatically."""
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The sales order was not found."))
        if order.cc_textile_full_cash:
            # Cash bill money is registered on the small invoice, never in
            # accounting — reuse the tablet's small-invoice payment flow.
            cash_invoice = order._cc_textile_standalone_small_invoices()[:1]
            if not cash_invoice:
                raise UserError(_("Create the cash bill before registering a payment."))
            return self.cc_textile_tablet_pay_small_invoice(
                cash_invoice.id,
                amount=amount or cash_invoice.remaining_amount,
                date=date,
                reference=reference,
            )
        invoice = order._cc_textile_tablet_primary_invoice()
        if not invoice:
            raise UserError(_("Create an invoice before registering a payment."))
        if invoice.state != "posted":
            raise UserError(_("Post the invoice before registering a payment."))
        if invoice.payment_state not in ("not_paid", "partial"):
            raise UserError(_("This invoice is already paid."))
        wizard_vals = {
            "payment_date": date or fields.Date.context_today(order),
            "journal_id": order._cc_textile_tablet_default_payment_journal().id,
            "communication": reference or invoice.name,
        }
        if amount:
            wizard_vals["amount"] = float(amount)
        wizard = self.env["account.payment.register"].with_context(
            active_model="account.move",
            active_ids=invoice.ids,
        ).create(wizard_vals)
        wizard.action_create_payments()
        return order._cc_textile_tablet_payload()

    def _cc_textile_tablet_default_payment_journal(self):
        self.ensure_one()
        Journal = self.env["account.journal"]
        journal = Journal.search([
            ("type", "in", ("bank", "cash")),
            ("company_id", "=", self.company_id.id),
        ], order="type desc", limit=1)  # 'cash' < 'bank' alphabetically -> bank first
        if not journal:
            raise UserError(_("No bank or cash journal is configured for payments."))
        return journal

    # ── delete ───────────────────────────────────────────────────────────────
    @api.model
    def cc_textile_tablet_delete_order(self, order_id):
        order = self.browse(order_id).exists()
        if not order:
            return {"ok": True, "id": order_id}
        if order.state not in ("draft", "sent", "cancel"):
            raise UserError(_("Only draft or cancelled orders can be deleted. Cancel the order first."))
        name = order.name
        order.unlink()
        return {"ok": True, "id": order_id, "name": name}

    # ── small bills ──────────────────────────────────────────────────────────
    def _cc_textile_tablet_small_bill_payload(self):
        self.ensure_one()
        currency = self.currency_id
        # Off-record amount that will move to the small bill (prospective from
        # the % while still a quotation, or actual once a bill is confirmed).
        off_record = sum(self.order_line.mapped("cc_textile_small_bill_amount"))
        base = {
            "small_bill_discount": self.cc_textile_small_bill_discount or 0.0,
            "small_bill_off_record": off_record,
            "small_bill_off_record_display": format_amount(self.env, off_record, currency),
            "small_bills": [],
            "small_invoices": [],
            "small_bill_lines": [],
            "small_bill_total": 0.0,
            "small_bill_paid": 0.0,
            "small_bill_due": 0.0,
            "small_bill_total_display": format_amount(self.env, 0.0, currency),
            "small_bill_paid_display": format_amount(self.env, 0.0, currency),
            "small_bill_due_display": format_amount(self.env, 0.0, currency),
            "small_bill_payment_state": False,
            "can_set_small_bill": False,
        }
        if not self.env["res.config.settings"]._cc_textile_small_bills_enabled():
            return {**base, "small_bills_enabled": False}

        bills = self.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
        small_invoices = self.env["cc.textile.small.invoice"].search([
            ("sale_order_id", "=", self.id),
            ("state", "!=", "cancelled"),
        ])
        si_total = sum(small_invoices.mapped("total_amount"))
        si_paid = sum(small_invoices.mapped("paid_amount"))
        si_due = sum(small_invoices.mapped("remaining_amount"))
        if not small_invoices:
            sb_pay_state = False
        elif float_is_zero(si_due, precision_rounding=currency.rounding):
            sb_pay_state = "paid"
        elif si_paid > 0:
            sb_pay_state = "partial"
        else:
            sb_pay_state = "not_paid"
        can_set = (
            self.state in ("draft", "sent", "sale", "done")
            and not self.cc_textile_full_cash
            and not self._cc_textile_has_invoice()
            and not self._cc_textile_get_active_small_bills()
        )
        return {
            **base,
            "small_bills_enabled": True,
            "full_cash": self.cc_textile_full_cash,
            "small_bills": [self._cc_textile_tablet_small_bill_row(bill) for bill in bills],
            "small_invoices": [self._cc_textile_tablet_small_invoice_row(si) for si in small_invoices],
            "small_bill_total": si_total,
            "small_bill_paid": si_paid,
            "small_bill_due": si_due,
            "small_bill_total_display": format_amount(self.env, si_total, currency),
            "small_bill_paid_display": format_amount(self.env, si_paid, currency),
            "small_bill_due_display": format_amount(self.env, si_due, currency),
            "small_bill_payment_state": sb_pay_state,
            "can_set_small_bill": can_set,
            "small_bill_lines": [self._cc_textile_tablet_split_line_row(line) for line in self._cc_textile_tablet_split_lines()] if can_set else [],
        }

    def _cc_textile_tablet_split_lines(self):
        """Sellable rows shown in the split editor — mirrors the tablet's
        visible lines so combo components and section/note lines are hidden."""
        self.ensure_one()
        return self.order_line.filtered(
            lambda line: not line.display_type
            and not line.combo_item_id
            and not line._is_global_discount()
            and not line.is_downpayment
        ).sorted("sequence")

    def _cc_textile_tablet_split_components(self, line):
        """Priced sale lines a visible row stands for (combo -> its components)."""
        if line.product_type == "combo":
            return line.linked_line_ids.filtered("combo_item_id") or line
        return line

    def _cc_textile_tablet_split_line_row(self, line):
        components = self._cc_textile_tablet_split_components(line)
        original = self.currency_id.round(sum(c._cc_textile_get_original_subtotal() for c in components))
        return {
            "line_id": line.id,
            "name": line.product_id.with_context(display_default_code=False).display_name,
            "quantity": line.product_uom_qty,
            "uom": line.product_uom_id.name,
            "original_amount": original,
            "original_amount_display": format_amount(self.env, original, self.currency_id),
        }

    def _cc_textile_tablet_small_bill_row(self, bill):
        return {
            "id": bill.id,
            "name": bill.name,
            "state": bill.state,
            "total_amount": bill.total_amount,
            "total_amount_display": format_amount(self.env, bill.total_amount, bill.currency_id),
        }

    def _cc_textile_tablet_small_invoice_row(self, small_invoice):
        return {
            "id": small_invoice.id,
            "name": small_invoice.name,
            "state": small_invoice.state,
            "payment_state": small_invoice.payment_state or "",
            "total_amount": small_invoice.total_amount,
            "paid_amount": small_invoice.paid_amount,
            "remaining_amount": small_invoice.remaining_amount,
            "total_amount_display": format_amount(self.env, small_invoice.total_amount, small_invoice.currency_id),
            "paid_amount_display": format_amount(self.env, small_invoice.paid_amount, small_invoice.currency_id),
            "remaining_amount_display": format_amount(self.env, small_invoice.remaining_amount, small_invoice.currency_id),
            "can_pay": small_invoice.state == "confirmed" and small_invoice.payment_state in ("not_paid", "partial"),
        }

    @api.model
    def cc_textile_tablet_set_small_bill_discount(self, order_id, percent):
        """Set/clear the off-book small-bill split percentage on an order.

        On invoice creation this auto-creates and confirms the small bill and
        the matching small invoice (see cc_textile_small_bills).
        """
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The sales order was not found."))
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if order.cc_textile_full_cash:
            raise UserError(_("This is a full cash order: its small-bill split is fixed at 100%."))
        try:
            percent = float(percent or 0.0)
        except (TypeError, ValueError):
            raise UserError(_("Enter a valid small bill percentage."))
        if percent < 0.0 or percent > 100.0:
            raise UserError(_("Small bill discount must be between 0 and 100."))
        order.cc_textile_small_bill_discount = percent
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_create_small_bill(self, order_id, lines):
        """Create + confirm a small bill from per-line amounts (manual split).

        Each entry in ``lines`` is {"line_id": int, "small_bill_amount": float}.
        The order-level percentage is reset to 0 afterwards so invoicing uses
        the explicit per-line split instead of trying to auto-create a bill.
        """
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The sales order was not found."))
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        if order.cc_textile_full_cash:
            raise UserError(_("This is a full cash order: use Create Invoice to issue its cash bill."))
        if order._cc_textile_has_invoice():
            raise UserError(_("You cannot create a small bill after an invoice exists."))
        if order._cc_textile_get_active_small_bills():
            raise UserError(_("Cancel or review the existing small bill first."))

        SaleLine = self.env["sale.order.line"]
        bill_lines = []
        for entry in lines or []:
            sale_line = SaleLine.browse(int(entry.get("line_id") or 0)).exists()
            if not sale_line or sale_line.order_id != order:
                continue
            try:
                small_amount = float(entry.get("small_bill_amount") or 0.0)
            except (TypeError, ValueError):
                raise UserError(_("Enter valid small-bill amounts."))
            if small_amount <= 0.0:
                continue
            original = order.currency_id.round(sale_line._cc_textile_get_original_subtotal())
            small_amount = order.currency_id.round(small_amount)
            if small_amount > original:
                raise UserError(_(
                    "Small-bill amount for %(line)s cannot exceed the line total %(total)s.",
                    line=sale_line.product_id.display_name,
                    total=format_amount(self.env, original, order.currency_id),
                ))
            bill_lines.append(Command.create({
                "sale_order_line_id": sale_line.id,
                "original_amount": original,
                "billed_amount": original - small_amount,
                "small_bill_amount": small_amount,
            }))
        if not bill_lines:
            raise UserError(_("Enter a small-bill amount for at least one line."))

        bill = self.env["cc.textile.small.bill"].create({
            "sale_order_id": order.id,
            "line_ids": bill_lines,
        })
        bill.action_confirm()
        # Confirmation syncs an order-level percentage; clear it so invoicing
        # relies on the explicit per-line split (and does not auto-create a
        # second bill) while keeping the per-line booked discounts intact.
        order.with_context(
            cc_textile_allow_small_bill_discount_sync=True,
            cc_textile_skip_small_bill_sync=True,
        ).cc_textile_small_bill_discount = 0.0
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_pay_small_invoice(self, small_invoice_id, amount=None, date=None, reference=""):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()
        small_invoice = self.env["cc.textile.small.invoice"].browse(small_invoice_id).exists()
        if not small_invoice:
            raise UserError(_("The small bill invoice was not found."))
        if small_invoice.state != "confirmed":
            raise UserError(_("Payments can only be added to confirmed small bill invoices."))
        try:
            amount = float(amount or 0.0)
        except (TypeError, ValueError):
            raise UserError(_("Enter a valid amount."))
        if amount <= 0.0:
            raise UserError(_("Enter an amount greater than zero."))
        self.env["cc.textile.small.invoice.payment"].create({
            "small_invoice_id": small_invoice.id,
            "amount": amount,
            "method": "cash",  # method isn't tracked from the tablet
            "date": date or fields.Date.context_today(self),
            "reference": reference or "",
        })
        return small_invoice.sale_order_id._cc_textile_tablet_payload()
