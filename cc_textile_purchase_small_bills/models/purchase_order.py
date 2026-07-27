from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_compare, float_is_zero


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    cc_textile_purchase_small_bill_ids = fields.One2many(
        "cc.textile.purchase.small.bill",
        "purchase_order_id",
        string="Purchase Small Bill Records",
        copy=False,
    )
    cc_textile_purchase_small_invoice_ids = fields.One2many(
        "cc.textile.purchase.small.invoice",
        "purchase_order_id",
        string="Purchase Small Invoice Records",
        copy=False,
    )
    cc_textile_full_cash = fields.Boolean(
        string="Full Cash Bill",
        copy=False,
        tracking=True,
        help="The whole order is settled through the purchase small-bill (CH) register: "
        "the order uses the CH numbering series and no vendor bill is ever created — "
        "a standalone cash bill is issued instead.",
    )
    cc_textile_regular_name = fields.Char(
        copy=False,
        help="Original standard order reference, restored if the Full Cash flag is removed.",
    )
    cc_textile_cash_invoice_count = fields.Integer(
        compute="_compute_cc_textile_cash_invoice_count",
        string="Cash Bills",
    )
    cc_textile_small_bill_discount = fields.Float(
        string="Order Discount (%)",
        copy=False,
        help="Discount percentage moved into the non-accounting purchase small-bill register.",
    )
    cc_textile_small_bill_count = fields.Integer(
        compute="_compute_cc_textile_small_bill_totals",
        string="Purchase Small Bills",
        store=True,
    )
    cc_textile_has_small_bill = fields.Boolean(
        compute="_compute_cc_textile_small_bill_totals",
        string="Has Small Bill",
        store=True,
    )
    cc_textile_small_bill_total = fields.Monetary(
        compute="_compute_cc_textile_small_bill_totals",
        string="Purchase Small Bills Total",
        currency_field="currency_id",
        store=True,
    )
    cc_textile_has_active_invoice = fields.Boolean(
        compute="_compute_cc_textile_has_active_invoice",
        string="Has Active Vendor Bill",
    )
    cc_textile_small_bill_ref = fields.Char(
        compute="_compute_cc_textile_small_bill_ref",
        string="Order Ref",
        store=True,
        help="Reference number(s) of the confirmed purchase small bill(s) linked to this order.",
    )

    @api.depends(
        "cc_textile_purchase_small_bill_ids.state",
        "cc_textile_purchase_small_bill_ids.total_amount",
    )
    def _compute_cc_textile_small_bill_totals(self):
        for order in self:
            bills = order.cc_textile_purchase_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
            order.cc_textile_small_bill_count = len(bills)
            order.cc_textile_has_small_bill = bool(bills)
            order.cc_textile_small_bill_total = sum(bills.mapped("total_amount"))

    @api.depends(
        "cc_textile_purchase_small_bill_ids.name",
        "cc_textile_purchase_small_bill_ids.state",
    )
    def _compute_cc_textile_small_bill_ref(self):
        for order in self:
            bills = order.cc_textile_purchase_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
            order.cc_textile_small_bill_ref = ", ".join(bills.mapped("name")) or False

    @api.depends("invoice_ids.state")
    def _compute_cc_textile_has_active_invoice(self):
        for order in self:
            order.cc_textile_has_active_invoice = bool(
                order.invoice_ids.filtered(lambda move: move.state != "cancel")
            )

    @api.depends(
        "cc_textile_purchase_small_invoice_ids.state",
        "cc_textile_purchase_small_invoice_ids.account_move_id",
    )
    def _compute_cc_textile_cash_invoice_count(self):
        for order in self:
            order.cc_textile_cash_invoice_count = len(order._cc_textile_standalone_small_invoices())

    def _cc_textile_standalone_small_invoices(self):
        """Non-cancelled cash bills (purchase small bills without a vendor bill)."""
        self.ensure_one()
        return self.cc_textile_purchase_small_invoice_ids.filtered(
            lambda invoice: not invoice.account_move_id and invoice.state != "cancelled"
        )

    @api.depends("cc_textile_full_cash")
    def _get_invoiced(self):
        super()._get_invoiced()
        # Full-cash orders are settled through the CH register only: keep them
        # out of the "Waiting Bills" queue and hide the Create Bill button.
        self.filtered("cc_textile_full_cash").invoice_status = "no"

    def _cc_textile_small_bills_enabled(self):
        return self.env["res.config.settings"]._cc_textile_purchase_small_bills_enabled()

    def _cc_textile_ensure_small_bills_enabled(self):
        self.env["res.config.settings"]._cc_textile_ensure_purchase_small_bills_enabled()

    def _cc_textile_has_invoice(self):
        self.ensure_one()
        return self.cc_textile_has_active_invoice

    @api.constrains("cc_textile_small_bill_discount")
    def _check_cc_textile_small_bill_discount(self):
        for order in self:
            if order.cc_textile_small_bill_discount < 0.0 or order.cc_textile_small_bill_discount > 100.0:
                raise ValidationError(_("Purchase small bill discount must be between 0 and 100."))

    @api.constrains("cc_textile_full_cash", "cc_textile_small_bill_discount")
    def _check_cc_textile_full_cash_discount(self):
        for order in self:
            if order.cc_textile_full_cash and float_compare(
                order.cc_textile_small_bill_discount, 100.0, precision_digits=2
            ):
                raise ValidationError(_("A full cash purchase order keeps its small-bill discount at 100%."))

    @api.onchange("cc_textile_small_bill_discount")
    def _onchange_cc_textile_small_bill_discount(self):
        for order in self:
            order._cc_textile_apply_small_bill_line_discount()

    @api.onchange("cc_textile_full_cash")
    def _onchange_cc_textile_full_cash(self):
        for order in self:
            if order.cc_textile_full_cash:
                order.cc_textile_small_bill_discount = 100.0
            elif float_compare(order.cc_textile_small_bill_discount, 100.0, precision_digits=2) == 0:
                order.cc_textile_small_bill_discount = 0.0
            order._cc_textile_apply_small_bill_line_discount()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("cc_textile_full_cash"):
                self._cc_textile_ensure_small_bills_enabled()
                vals["cc_textile_small_bill_discount"] = 100.0
                if vals.get("name", _("New")) in (_("New"), "New", "/", False):
                    vals["name"] = self._cc_textile_next_cash_purchase_order_name(vals.get("company_id"))
        if any(vals.get("cc_textile_small_bill_discount") for vals in vals_list):
            self._cc_textile_ensure_small_bills_enabled()
        orders = super().create(vals_list)
        orders.filtered("cc_textile_small_bill_discount")._cc_textile_apply_small_bill_discount()
        return orders

    def write(self, vals):
        toggled_on = toggled_off = self.browse()
        if "cc_textile_full_cash" in vals:
            self._cc_textile_ensure_small_bills_enabled()
            wanted = bool(vals["cc_textile_full_cash"])
            toggling = self.filtered(lambda order: order.cc_textile_full_cash != wanted)
            for order in toggling:
                if order.state not in ("draft", "sent"):
                    raise UserError(_("The Full Cash Bill flag can only be changed on draft RFQs."))
                if order._cc_textile_has_invoice():
                    raise UserError(_("You cannot change the Full Cash Bill flag after a vendor bill exists."))
                if order._cc_textile_get_active_small_bills() or order._cc_textile_standalone_small_invoices():
                    raise UserError(_("You cannot change the Full Cash Bill flag after a cash bill exists."))
            if toggling:
                toggled_on = toggling if wanted else self.browse()
                toggled_off = toggling if not wanted else self.browse()
                # Keep the 100 <-> 0 discount in sync in the SAME write so the
                # full-cash/discount constraint never sees a half-updated order.
                if wanted:
                    vals = dict(vals, cc_textile_small_bill_discount=100.0)
                elif "cc_textile_small_bill_discount" not in vals:
                    vals = dict(vals, cc_textile_small_bill_discount=0.0)
        changing_discount = "cc_textile_small_bill_discount" in vals
        if changing_discount and vals.get("cc_textile_small_bill_discount"):
            self._cc_textile_ensure_small_bills_enabled()
        if changing_discount and not self.env.context.get("cc_textile_allow_purchase_small_bill_discount_sync"):
            for order in self:
                if order._cc_textile_has_invoice():
                    raise UserError(_("You cannot apply or change a purchase small bill discount after a vendor bill exists."))
                if order._cc_textile_get_active_small_bills():
                    raise UserError(_("You cannot change a purchase small bill discount after a small bill exists."))
        result = super().write(vals)
        for order in toggled_on:
            order.write({
                "cc_textile_regular_name": order.cc_textile_regular_name or order.name,
                "name": order._cc_textile_next_cash_purchase_order_name(order.company_id.id),
            })
        for order in toggled_off:
            order.write({
                "name": order.cc_textile_regular_name
                or self.env["ir.sequence"].with_company(order.company_id).next_by_code("purchase.order")
                or order.name,
                "cc_textile_regular_name": False,
            })
        if not self.env.context.get("cc_textile_skip_purchase_small_bill_sync") and (
            changing_discount or "order_line" in vals
        ):
            self._cc_textile_apply_small_bill_discount()
        return result

    @api.model
    def _cc_textile_next_cash_purchase_order_name(self, company_id=None):
        return (
            self.env["ir.sequence"].with_company(company_id).next_by_code("cc.textile.cash.purchase.order")
            or "New"
        )

    def _cc_textile_get_small_bill_purchase_lines(self):
        self.ensure_one()
        return self.order_line.filtered(lambda line: not line.display_type and not line.is_downpayment)

    def _cc_textile_apply_small_bill_line_discount(self):
        for order in self:
            if order.cc_textile_small_bill_discount:
                order._cc_textile_ensure_small_bills_enabled()
            lines = order._cc_textile_get_small_bill_purchase_lines()
            lines.update({"discount": order.cc_textile_small_bill_discount or 0.0})

    def _cc_textile_apply_small_bill_discount(self):
        for order in self:
            percentage = order.cc_textile_small_bill_discount or 0.0
            if percentage and not order._cc_textile_small_bills_enabled():
                raise UserError(_("Enable the Purchase Small Bills Register access right on your user before applying a purchase small bill discount."))
            if order._cc_textile_has_invoice():
                raise UserError(_("You cannot apply or change a purchase small bill discount after a vendor bill exists."))
            if percentage and not order._cc_textile_get_small_bill_purchase_lines():
                raise UserError(_("There are no purchase order lines to split."))
            order._cc_textile_get_small_bill_purchase_lines().with_context(
                cc_textile_skip_purchase_small_bill_sync=True
            ).write({"discount": percentage})

    def _cc_textile_get_active_small_bills(self):
        self.ensure_one()
        return self.cc_textile_purchase_small_bill_ids.filtered(lambda bill: bill.state in ("draft", "confirmed"))

    def _cc_textile_create_small_bill_from_discount(self):
        for order in self:
            percentage = order.cc_textile_small_bill_discount or 0.0
            if not order._cc_textile_small_bills_enabled():
                if percentage or order._cc_textile_get_active_small_bills():
                    order._cc_textile_ensure_small_bills_enabled()
                continue
            if order._cc_textile_has_invoice():
                continue
            lines = order._cc_textile_get_small_bill_purchase_lines()
            if percentage and not lines:
                raise UserError(_("There are no purchase order lines to split."))
            if float_is_zero(percentage, precision_digits=2):
                continue

            active_bills = order._cc_textile_get_active_small_bills()
            if active_bills:
                raise UserError(_("Cancel or review existing purchase small bills before creating a vendor bill."))

            bill_lines = []
            for line in lines:
                values = line._cc_textile_prepare_small_bill_line_values(percentage)
                if not float_is_zero(values["small_bill_amount"], precision_rounding=line.currency_id.rounding):
                    bill_lines.append(Command.create(values))

            if not bill_lines:
                return

            bill = self.env["cc.textile.purchase.small.bill"].create({
                "purchase_order_id": order.id,
                "line_ids": bill_lines,
            })
            bill.action_confirm()

    def action_cc_textile_view_small_bills(self):
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "cc_textile_purchase_small_bills.action_purchase_small_bills"
        )
        small_bills = self.cc_textile_purchase_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
        if len(small_bills) == 1:
            action["res_id"] = small_bills.id
            action["view_mode"] = "form"
            action["views"] = [(False, "form")]
            action.pop("domain", None)
        else:
            action["domain"] = [("id", "in", small_bills.ids)]
        action["context"] = {"default_purchase_order_id": self.id}
        return action

    def _cc_textile_billable_lines(self):
        """Order lines that actually have something to put on a vendor bill."""
        self.ensure_one()
        precision = self.env["decimal.precision"].precision_get("Product Unit")
        return self.order_line.filtered(
            lambda line: not line.display_type
            and not float_is_zero(line.qty_to_invoice, precision_digits=precision)
        )

    def _cc_textile_check_billable(self):
        """Refuse to bill a CH order while nothing is billable.

        Billing anyway confirms the CH register — which locks the split and cannot
        be changed afterwards — against a zero-amount vendor bill. The usual cause
        is a product billed on *received* quantities whose goods have not arrived
        yet, so ``qty_to_invoice`` is 0 on every line.
        """
        for order in self:
            if not order.cc_textile_small_bill_discount and not order._cc_textile_get_active_small_bills():
                # Not a CH order: leave the standard behaviour untouched.
                continue
            if order._cc_textile_billable_lines():
                continue
            pending_receipt = order.order_line.filtered(
                lambda line: not line.display_type
                and line.product_id.purchase_method == "receive"
                and line.qty_received < line.product_qty
            )
            if pending_receipt:
                raise UserError(_(
                    "Nothing can be billed on %(order)s yet: %(products)s are billed on "
                    "received quantities and have not been received. Validate the receipt "
                    "first — billing now would lock the CH split against a zero bill.",
                    order=order.name,
                    products=", ".join(pending_receipt.product_id.mapped("display_name")),
                ))
            raise UserError(_(
                "Nothing left to bill on %(order)s: every line is already fully billed.",
                order=order.name,
            ))

    def action_create_invoice(self, attachment_ids=False):
        full_cash_orders = self.filtered("cc_textile_full_cash")
        if full_cash_orders:
            raise UserError(_(
                "%(orders)s are full cash purchase orders: they never get a vendor bill. "
                "Use the Create Cash Bill button instead.",
                orders=", ".join(full_cash_orders.mapped("name")),
            ))
        self._cc_textile_check_billable()
        self._cc_textile_create_small_bill_from_discount()
        # action_create_invoice returns an action dict, not the created moves —
        # diff invoice_ids (a stored compute on order_line.invoice_lines.move_id)
        # to find what this call produced.
        before = self.invoice_ids
        action = super().action_create_invoice(attachment_ids=attachment_ids)
        self.invalidate_recordset(["invoice_ids"])
        (self.invoice_ids - before)._cc_textile_create_purchase_small_invoices()
        return action

    # ------------------------------------------------------------------
    # Full cash (CH) purchase orders
    # ------------------------------------------------------------------
    def action_cc_textile_create_cash_bill(self):
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        if not self.cc_textile_full_cash:
            raise UserError(_("Only full cash purchase orders can issue a cash bill."))
        if self.state != "purchase":
            raise UserError(_("Confirm the order before creating its cash bill."))
        if self._cc_textile_has_invoice():
            raise UserError(_("This order already has a vendor bill."))
        if self._cc_textile_standalone_small_invoices():
            raise UserError(_("A cash bill already exists for this order."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Cash Bill"),
            "res_model": "cc.textile.purchase.cash.bill.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_purchase_order_id": self.id},
        }

    def action_cc_textile_view_cash_invoices(self):
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        action = self.env["ir.actions.actions"]._for_xml_id(
            "cc_textile_purchase_small_bills.action_purchase_small_invoices"
        )
        cash_invoices = self._cc_textile_standalone_small_invoices()
        if len(cash_invoices) == 1:
            action["res_id"] = cash_invoices.id
            action["view_mode"] = "form"
            action["views"] = [(False, "form")]
            action.pop("domain", None)
        else:
            action["domain"] = [("id", "in", cash_invoices.ids)]
        return action

    def _cc_textile_create_cash_bill(
        self,
        invoice_date=None,
        lr_no=False,
        vendor_bill_ref=False,
        package_count=0,
        total_set=0,
    ):
        """Issue the cash bill of a full cash purchase order: create + confirm the
        small bill, snapshot the standalone purchase small invoice (no account.move),
        then validate the pending receipt. Returns the cash bill.
        """
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        if not self.cc_textile_full_cash:
            raise UserError(_("Only full cash purchase orders can issue a cash bill."))
        if self.state != "purchase":
            raise UserError(_("Confirm the order before creating its cash bill."))
        if self._cc_textile_has_invoice():
            raise UserError(_("This order already has a vendor bill."))
        if self._cc_textile_standalone_small_invoices():
            raise UserError(_("A cash bill already exists for this order."))
        if float_compare(self.cc_textile_small_bill_discount, 100.0, precision_digits=2):
            raise UserError(_("A full cash purchase order keeps its small-bill discount at 100%."))

        # 1. Purchase small bill register entry (created and confirmed, exactly as
        #    the WT billing flow does through action_create_invoice).
        self._cc_textile_create_small_bill_from_discount()
        bill = self._cc_textile_get_active_small_bills().filtered(
            lambda bill: bill.state == "confirmed"
        )[:1]
        if not bill:
            raise UserError(_("There is nothing to put on the cash bill."))

        # 2. Standalone cash bill (purchase small invoice without a vendor bill).
        line_commands = []
        for bill_line in bill.line_ids:
            purchase_line = bill_line.purchase_order_line_id
            line_commands.append(Command.create({
                "sequence": purchase_line.sequence,
                "purchase_order_line_id": purchase_line.id,
                "product_id": purchase_line.product_id.id,
                "name": purchase_line.name,
                "product_uom_id": purchase_line.product_uom_id.id,
                "quantity": purchase_line.product_qty,
                "price_unit": purchase_line.price_unit,
                "discount": purchase_line.discount,
                "billed_amount": bill_line.billed_amount,
                "small_bill_amount": bill_line.small_bill_amount,
            }))
        cash_invoice = self.env["cc.textile.purchase.small.invoice"].with_context(
            cc_textile_create_purchase_small_invoice=True
        ).create({
            "purchase_order_id": self.id,
            "small_bill_id": bill.id,
            "invoice_date": invoice_date or fields.Date.context_today(self),
            "cc_textile_lr_no": lr_no or False,
            "cc_textile_vendor_bill_ref": vendor_bill_ref or False,
            "cc_textile_package_count": int(package_count or 0),
            "cc_textile_total_set": int(total_set or 0),
            "line_ids": line_commands,
        })

        # 3. Confirming the cash bill confirms the receipt (same behaviour as
        #    posting a WT vendor bill) — stock comes in through the picking.
        self._cc_textile_cash_validate_receipts()
        return cash_invoice

    def _cc_textile_cash_receipts_to_validate(self):
        """Incoming receipts of the order still to validate."""
        self.ensure_one()
        return self.picking_ids.filtered(
            lambda picking: picking.picking_type_code == "incoming"
            and picking.state not in ("done", "cancel")
        )

    def _cc_textile_cash_validate_receipts(self):
        """Validate the incoming receipts of a full cash purchase order.

        Runs in the cash-bill transaction on purpose: if a receipt cannot be
        validated the error propagates and the cash bill creation rolls back.
        """
        for order in self:
            pickings = order._cc_textile_cash_receipts_to_validate()
            if not pickings:
                continue
            to_assign = pickings.filtered(lambda picking: picking.state in ("confirmed", "waiting"))
            if to_assign:
                to_assign.action_assign()
            for stock_move in pickings.move_ids:
                if stock_move.state in ("done", "cancel"):
                    continue
                stock_move.quantity = stock_move.product_uom_qty
                stock_move.picked = True
            pickings.with_context(
                skip_backorder=True,
                picking_ids_not_to_backorder=pickings.ids,
            ).button_validate()


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    cc_textile_small_bill_line_ids = fields.One2many(
        "cc.textile.purchase.small.bill.line",
        "purchase_order_line_id",
        string="Purchase Small Bill Lines",
        copy=False,
    )
    cc_textile_small_bill_amount = fields.Monetary(
        compute="_compute_cc_textile_small_bill_amounts",
        string="Small Bill Amount",
        currency_field="currency_id",
        store=True,
    )

    @api.depends(
        "price_subtotal",
        "price_unit",
        "product_qty",
        "discount",
        "order_id.cc_textile_small_bill_discount",
        "cc_textile_small_bill_line_ids.original_amount",
        "cc_textile_small_bill_line_ids.small_bill_amount",
        "cc_textile_small_bill_line_ids.small_bill_id.state",
    )
    def _compute_cc_textile_small_bill_amounts(self):
        for line in self:
            small_bill_amount = sum(
                line.cc_textile_small_bill_line_ids.filtered(
                    lambda bill_line: bill_line.small_bill_id.state == "confirmed"
                ).mapped("small_bill_amount")
            )
            if (
                not small_bill_amount
                and not line.display_type
                and not line.is_downpayment
                and line.order_id.cc_textile_small_bill_discount
            ):
                values = line._cc_textile_prepare_small_bill_line_values(
                    line.order_id.cc_textile_small_bill_discount
                )
                small_bill_amount = values["small_bill_amount"]
            line.cc_textile_small_bill_amount = small_bill_amount

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        orders = lines.order_id.filtered("cc_textile_small_bill_discount")
        if orders and not self.env.context.get("cc_textile_skip_purchase_small_bill_sync"):
            orders._cc_textile_apply_small_bill_discount()
        return lines

    def write(self, vals):
        if "discount" in vals and not self.env.context.get("cc_textile_allow_purchase_small_bill_discount_sync"):
            locked_lines = self.filtered(
                lambda line: line.order_id.cc_textile_small_bill_discount
                and (line.order_id._cc_textile_has_invoice() or line.order_id._cc_textile_get_active_small_bills())
            )
            if locked_lines:
                raise UserError(_("You cannot change a purchase small bill discount after a small bill or vendor bill exists."))
        result = super().write(vals)
        watched_fields = {"product_id", "product_qty", "price_unit", "discount", "display_type", "is_downpayment"}
        if not self.env.context.get("cc_textile_skip_purchase_small_bill_sync") and watched_fields.intersection(vals):
            self.order_id.filtered("cc_textile_small_bill_discount")._cc_textile_apply_small_bill_discount()
        return result

    def _cc_textile_get_original_subtotal(self):
        self.ensure_one()
        active_lines = self.cc_textile_small_bill_line_ids.filtered(
            lambda bill_line: bill_line.small_bill_id.state == "confirmed"
        )
        if active_lines:
            return max(active_lines.mapped("original_amount"))
        if self.discount != 100.0:
            return self.price_subtotal * 100.0 / (100.0 - self.discount)
        return self.price_unit * self.product_qty

    def _cc_textile_prepare_small_bill_line_values(self, discount_percentage=None):
        self.ensure_one()
        percentage = self.discount if discount_percentage is None else discount_percentage
        original_amount = self.currency_id.round(self._cc_textile_get_original_subtotal())
        small_bill_amount = self.currency_id.round(original_amount * (percentage or 0.0) / 100.0)
        billed_amount = original_amount - small_bill_amount
        return {
            "purchase_order_line_id": self.id,
            "original_amount": original_amount,
            "billed_amount": billed_amount,
            "small_bill_amount": small_bill_amount,
        }

    def _cc_textile_set_booked_subtotal(self, booked_subtotal):
        self.ensure_one()
        original_amount = self._cc_textile_get_original_subtotal()
        if float_is_zero(original_amount, precision_rounding=self.currency_id.rounding):
            discount = 0.0
        else:
            discount = max(min((original_amount - booked_subtotal) / original_amount * 100.0, 100.0), 0.0)
        self.with_context(
            cc_textile_allow_purchase_small_bill_discount_sync=True,
            cc_textile_skip_purchase_small_bill_sync=True,
        ).write({"discount": discount})

    def _cc_textile_already_billed_small_bill_amount(self):
        """CH amount of this line already snapshotted onto earlier vendor bills."""
        self.ensure_one()
        return sum(
            self.env["cc.textile.purchase.small.invoice.line"].search([
                ("purchase_order_line_id", "=", self.id),
                ("small_invoice_id.account_move_id", "!=", False),
                ("small_invoice_id.state", "!=", "cancelled"),
            ]).mapped("small_bill_amount")
        )

    def _cc_textile_billed_small_bill_amount(self, quantity):
        """CH share carried by a vendor bill covering `quantity` units of this line.

        ``cc_textile_small_bill_amount`` is the CH amount of the whole ordered
        quantity. A bill that only covers part of it (partial receipt, staged
        billing) must carry only its share, and the bills together must never add
        up to more than the line's CH total.
        """
        self.ensure_one()
        currency = self.currency_id or self.order_id.currency_id
        total = self.cc_textile_small_bill_amount
        if float_is_zero(total, precision_rounding=currency.rounding):
            return 0.0

        remaining = max(total - self._cc_textile_already_billed_small_bill_amount(), 0.0)
        precision = self.env["decimal.precision"].precision_get("Product Unit")
        if float_is_zero(self.product_qty, precision_digits=precision):
            return currency.round(remaining)
        # Billing the rest of the line takes the exact remainder, so rounding on the
        # earlier bills can never leave a sliver of CH unallocated.
        billed_after = abs(self.qty_invoiced) + abs(quantity)
        if float_compare(billed_after, self.product_qty, precision_digits=precision) >= 0:
            return currency.round(remaining)
        share = currency.round(total * abs(quantity) / self.product_qty)
        return currency.round(min(share, remaining))

    def _prepare_account_move_line(self, move=False):
        vals = super()._prepare_account_move_line(move=move)
        vals["cc_textile_small_bill_amount"] = self._cc_textile_billed_small_bill_amount(
            vals.get("quantity") or 0.0
        )
        return vals
