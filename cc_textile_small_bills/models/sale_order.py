from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_compare, float_is_zero


class SaleOrder(models.Model):
    _inherit = "sale.order"

    cc_textile_small_bill_ids = fields.One2many(
        "cc.textile.small.bill",
        "sale_order_id",
        string="Small Bill Records",
        copy=False,
    )
    cc_textile_small_invoice_ids = fields.One2many(
        "cc.textile.small.invoice",
        "sale_order_id",
        string="Small Invoice Records",
        copy=False,
    )
    cc_textile_full_cash = fields.Boolean(
        string="Full Cash Bill",
        copy=False,
        tracking=True,
        help="The whole order is settled through the small-bill (CH) register: "
        "the order uses the CH numbering series and no customer invoice is ever "
        "created — a standalone cash bill is issued instead.",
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
        help="Discount percentage moved into the non-accounting small-bill register.",
    )
    cc_textile_small_bill_count = fields.Integer(
        compute="_compute_cc_textile_small_bill_totals",
        string="Small Bills",
        store=True,
    )
    cc_textile_has_small_bill = fields.Boolean(
        compute="_compute_cc_textile_small_bill_totals",
        string="Has Small Bill",
        store=True,
    )
    cc_textile_small_bill_total = fields.Monetary(
        compute="_compute_cc_textile_small_bill_totals",
        string="Small Bills Total",
        currency_field="currency_id",
        store=True,
    )
    cc_textile_cash_bill_total = fields.Monetary(
        compute="_compute_cc_textile_cash_bill_total",
        string="Cash Bill Total",
        currency_field="currency_id",
        store=True,
        help="Order value carried by the small-bill register: the total a full "
        "cash order bills, since its 100% discount keeps the standard totals at zero.",
    )
    cc_textile_has_active_invoice = fields.Boolean(
        compute="_compute_cc_textile_has_active_invoice",
        string="Has Active Invoice",
    )
    cc_textile_small_bill_ref = fields.Char(
        compute="_compute_cc_textile_small_bill_ref",
        string="Order Ref",
        store=True,
        help="Reference number(s) of the confirmed small bill(s) linked to this order.",
    )

    @api.depends(
        "cc_textile_small_bill_ids.state",
        "cc_textile_small_bill_ids.total_amount",
    )
    def _compute_cc_textile_small_bill_totals(self):
        for order in self:
            bills = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
            order.cc_textile_small_bill_count = len(bills)
            order.cc_textile_has_small_bill = bool(bills)
            order.cc_textile_small_bill_total = sum(bills.mapped("total_amount"))

    @api.depends(
        "cc_textile_small_bill_ids.name",
        "cc_textile_small_bill_ids.state",
    )
    def _compute_cc_textile_small_bill_ref(self):
        for order in self:
            bills = order.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
            order.cc_textile_small_bill_ref = ", ".join(bills.mapped("name")) or False

    @api.depends("order_line.cc_textile_small_bill_amount", "order_line.display_type", "order_line.is_downpayment")
    def _compute_cc_textile_cash_bill_total(self):
        for order in self:
            order.cc_textile_cash_bill_total = sum(
                order._cc_textile_get_small_bill_sale_lines().mapped("cc_textile_small_bill_amount")
            )

    @api.depends("invoice_ids.state")
    def _compute_cc_textile_has_active_invoice(self):
        for order in self:
            order.cc_textile_has_active_invoice = bool(order.invoice_ids.filtered(lambda move: move.state != "cancel"))

    @api.depends("cc_textile_small_invoice_ids.state", "cc_textile_small_invoice_ids.account_move_id")
    def _compute_cc_textile_cash_invoice_count(self):
        for order in self:
            order.cc_textile_cash_invoice_count = len(order._cc_textile_standalone_small_invoices())

    def _cc_textile_standalone_small_invoices(self):
        """Non-cancelled cash bills (small invoices without a customer invoice)."""
        self.ensure_one()
        return self.cc_textile_small_invoice_ids.filtered(
            lambda invoice: not invoice.account_move_id and invoice.state != "cancelled"
        )

    @api.depends("cc_textile_full_cash")
    def _compute_invoice_status(self):
        super()._compute_invoice_status()
        # Full-cash orders are settled through the CH register only: keep them
        # out of the "To Invoice" queue and hide the Create Invoice button.
        self.filtered("cc_textile_full_cash").invoice_status = "no"

    def _cc_textile_small_bills_enabled(self):
        return self.env["res.config.settings"]._cc_textile_small_bills_enabled()

    def _cc_textile_ensure_small_bills_enabled(self):
        self.env["res.config.settings"]._cc_textile_ensure_small_bills_enabled()

    def _cc_textile_has_invoice(self):
        self.ensure_one()
        return self.cc_textile_has_active_invoice

    @api.constrains("cc_textile_small_bill_discount")
    def _check_cc_textile_small_bill_discount(self):
        for order in self:
            if order.cc_textile_small_bill_discount < 0.0 or order.cc_textile_small_bill_discount > 100.0:
                raise ValidationError(_("Small bill discount must be between 0 and 100."))

    @api.constrains("cc_textile_full_cash", "cc_textile_small_bill_discount")
    def _check_cc_textile_full_cash_discount(self):
        for order in self:
            if order.cc_textile_full_cash and float_compare(
                order.cc_textile_small_bill_discount, 100.0, precision_digits=2
            ):
                raise ValidationError(_("A full cash order keeps its small-bill discount at 100%."))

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
                if vals.get("name", "New") in ("New", "/", False):
                    vals["name"] = self._cc_textile_next_cash_order_name(vals.get("company_id"))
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
                    raise UserError(_("The Full Cash Bill flag can only be changed on draft quotations."))
                if order._cc_textile_has_invoice():
                    raise UserError(_("You cannot change the Full Cash Bill flag after an invoice exists."))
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
        if changing_discount and not self.env.context.get("cc_textile_allow_small_bill_discount_sync"):
            for order in self:
                if order._cc_textile_has_invoice():
                    raise UserError(_("You cannot apply or change a small bill discount after an invoice exists."))
                if order._cc_textile_get_active_small_bills():
                    raise UserError(_("You cannot change a small bill discount after a small bill exists."))
        result = super().write(vals)
        for order in toggled_on:
            order.write({
                "cc_textile_regular_name": order.cc_textile_regular_name or order.name,
                "name": order._cc_textile_next_cash_order_name(order.company_id.id),
            })
        for order in toggled_off:
            order.write({
                "name": order.cc_textile_regular_name
                or self.env["ir.sequence"].with_company(order.company_id).next_by_code("sale.order")
                or order.name,
                "cc_textile_regular_name": False,
            })
        if not self.env.context.get("cc_textile_skip_small_bill_sync") and (
            changing_discount or "order_line" in vals
        ):
            self._cc_textile_apply_small_bill_discount()
        return result

    @api.model
    def _cc_textile_next_cash_order_name(self, company_id=None):
        return (
            self.env["ir.sequence"].with_company(company_id).next_by_code("cc.textile.cash.order")
            or "New"
        )

    def _cc_textile_get_small_bill_sale_lines(self):
        self.ensure_one()
        return self.order_line.filtered(lambda line: not line.display_type and not line.is_downpayment)

    def _cc_textile_apply_small_bill_line_discount(self):
        for order in self:
            if order.cc_textile_small_bill_discount:
                order._cc_textile_ensure_small_bills_enabled()
            lines = order._cc_textile_get_small_bill_sale_lines()
            lines.update({"discount": order.cc_textile_small_bill_discount or 0.0})

    def _cc_textile_apply_small_bill_discount(self):
        for order in self:
            percentage = order.cc_textile_small_bill_discount or 0.0
            if percentage and not order._cc_textile_small_bills_enabled():
                raise UserError(_("Enable the Small Bills Register access right on your user before applying a small bill discount."))
            if order._cc_textile_has_invoice():
                raise UserError(_("You cannot apply or change a small bill discount after an invoice exists."))
            if percentage and not order._cc_textile_get_small_bill_sale_lines():
                raise UserError(_("There are no sale order lines to split."))
            order._cc_textile_get_small_bill_sale_lines().with_context(
                cc_textile_skip_small_bill_sync=True
            ).write({"discount": percentage})

    def _cc_textile_get_active_small_bills(self):
        self.ensure_one()
        return self.cc_textile_small_bill_ids.filtered(lambda bill: bill.state in ("draft", "confirmed"))

    def _cc_textile_create_small_bill_from_discount(self):
        for order in self:
            percentage = order.cc_textile_small_bill_discount or 0.0
            if not order._cc_textile_small_bills_enabled():
                if percentage or order._cc_textile_get_active_small_bills():
                    order._cc_textile_ensure_small_bills_enabled()
                continue
            if order._cc_textile_has_invoice():
                continue
            lines = order._cc_textile_get_small_bill_sale_lines()
            if percentage and not lines:
                raise UserError(_("There are no sale order lines to split."))
            if float_is_zero(percentage, precision_digits=2):
                continue

            active_bills = order._cc_textile_get_active_small_bills()
            if active_bills:
                raise UserError(_("Cancel or review existing small bills before creating an invoice."))

            bill_lines = []
            for line in lines:
                values = line._cc_textile_prepare_small_bill_line_values(percentage)
                if not float_is_zero(values["small_bill_amount"], precision_rounding=line.currency_id.rounding):
                    bill_lines.append(Command.create(values))

            if not bill_lines:
                return

            bill = self.env["cc.textile.small.bill"].create({
                "sale_order_id": order.id,
                "line_ids": bill_lines,
            })
            bill.action_confirm()

    def action_cc_textile_view_small_bills(self):
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_small_bills.action_small_bills")
        small_bills = self.cc_textile_small_bill_ids.filtered(lambda bill: bill.state == "confirmed")
        if len(small_bills) == 1:
            action["res_id"] = small_bills.id
            action["view_mode"] = "form"
            action["views"] = [(False, "form")]
            action.pop("domain", None)
        else:
            action["domain"] = [("id", "in", small_bills.ids)]
        action["context"] = {"default_sale_order_id": self.id}
        return action

    def _create_invoices(self, grouped=False, final=False, date=None):
        full_cash_orders = self.filtered("cc_textile_full_cash")
        if full_cash_orders:
            raise UserError(_(
                "%(orders)s are full cash orders: they never get a customer invoice. "
                "Use the Create Cash Bill button instead.",
                orders=", ".join(full_cash_orders.mapped("name")),
            ))
        self._cc_textile_create_small_bill_from_discount()
        moves = super()._create_invoices(grouped=grouped, final=final, date=date)
        moves._cc_textile_create_small_invoices()
        return moves

    # ------------------------------------------------------------------
    # Full cash (CH) orders
    # ------------------------------------------------------------------
    def action_cc_textile_create_cash_bill(self):
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        if not self.cc_textile_full_cash:
            raise UserError(_("Only full cash orders can issue a cash bill."))
        if self.state != "sale":
            raise UserError(_("Confirm the order before creating its cash bill."))
        if self._cc_textile_has_invoice():
            raise UserError(_("This order already has a customer invoice."))
        if self._cc_textile_standalone_small_invoices():
            raise UserError(_("A cash bill already exists for this order."))
        wizard_vals = {
            "default_sale_order_id": self.id,
            "default_transport_partner_name": (
                self.cc_textile_transport_partner_name
                if "cc_textile_transport_partner_name" in self._fields
                else False
            ),
        }
        return {
            "type": "ir.actions.act_window",
            "name": _("Create Cash Bill"),
            "res_model": "cc.textile.cash.bill.wizard",
            "view_mode": "form",
            "target": "new",
            "context": wizard_vals,
        }

    def action_cc_textile_view_cash_invoices(self):
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_small_bills.action_small_invoices")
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
        transport_partner_name=False,
        package_count=0,
        total_set=0,
    ):
        """Issue the cash bill of a full cash order: create + confirm the small
        bill, snapshot the standalone small invoice (no account.move), then
        validate the pending delivery. Returns the cash invoice.

        Shared by the desktop wizard and the tablet RPC so both flows apply the
        exact same rules.
        """
        self.ensure_one()
        self._cc_textile_ensure_small_bills_enabled()
        if not self.cc_textile_full_cash:
            raise UserError(_("Only full cash orders can issue a cash bill."))
        if self.state != "sale":
            raise UserError(_("Confirm the order before creating its cash bill."))
        if self._cc_textile_has_invoice():
            raise UserError(_("This order already has a customer invoice."))
        if self._cc_textile_standalone_small_invoices():
            raise UserError(_("A cash bill already exists for this order."))
        if float_compare(self.cc_textile_small_bill_discount, 100.0, precision_digits=2):
            raise UserError(_("A full cash order keeps its small-bill discount at 100%."))
        lr_no = (lr_no or "").strip()
        if not lr_no and self._cc_textile_cash_deliveries_to_validate():
            raise UserError(_(
                "Set the LR No before confirming: confirming this cash bill validates "
                "its delivery, so the LR No is required as proof of dispatch.",
            ))

        # 1. Small bill register entry (created and confirmed, exactly as the
        #    WT invoicing flow does through _create_invoices).
        self._cc_textile_create_small_bill_from_discount()
        bill = self._cc_textile_get_active_small_bills().filtered(
            lambda bill: bill.state == "confirmed"
        )[:1]
        if not bill:
            raise UserError(_("There is nothing to put on the cash bill."))

        # 2. Standalone cash bill (small invoice without a customer invoice).
        line_commands = []
        for bill_line in bill.line_ids:
            sale_line = bill_line.sale_order_line_id
            line_commands.append(Command.create({
                "sequence": sale_line.sequence,
                "sale_order_line_id": sale_line.id,
                "product_id": sale_line.product_id.id,
                "name": sale_line.name,
                "product_uom_id": sale_line.product_uom_id.id,
                "quantity": sale_line.product_uom_qty,
                "price_unit": sale_line.price_unit,
                "discount": sale_line.discount,
                "billed_amount": bill_line.billed_amount,
                "small_bill_amount": bill_line.small_bill_amount,
            }))
        cash_invoice = self.env["cc.textile.small.invoice"].with_context(
            cc_textile_create_small_invoice=True
        ).create({
            "sale_order_id": self.id,
            "small_bill_id": bill.id,
            "invoice_date": invoice_date or fields.Date.context_today(self),
            "cc_textile_lr_no": lr_no,
            "cc_textile_transport_partner_name": transport_partner_name,
            "cc_textile_package_count": int(package_count or 0),
            "cc_textile_total_set": int(total_set or 0),
            "line_ids": line_commands,
        })
        cash_invoice._cc_textile_sync_cash_transport_partner_name()

        # 3. Confirming the cash bill confirms the delivery (same behaviour as
        #    posting a WT invoice) — inventory moves out through the picking.
        self._cc_textile_cash_validate_deliveries()
        return cash_invoice

    def _cc_textile_cash_deliveries_to_validate(self):
        """Outgoing deliveries of the order still to validate (mirrors the
        invoice auto-delivery module for the no-invoice cash flow)."""
        self.ensure_one()
        return self.picking_ids.filtered(
            lambda picking: picking.picking_type_code == "outgoing"
            and picking.state not in ("done", "cancel")
        )

    def _cc_textile_cash_validate_deliveries(self):
        """Validate the outgoing deliveries of a full cash order.

        Runs in the cash-bill transaction on purpose: if a delivery cannot be
        validated the error propagates and the cash bill creation rolls back —
        the same guarantee the invoice auto-delivery flow gives WT orders.
        """
        for order in self:
            pickings = order._cc_textile_cash_deliveries_to_validate()
            if not pickings:
                continue
            to_assign = pickings.filtered(lambda picking: picking.state in ("confirmed", "waiting"))
            if to_assign:
                to_assign.action_assign()
            for stock_move in pickings.move_ids:
                if stock_move.state in ("done", "cancel"):
                    continue
                # Deliver the full demand even when (partially) unreserved:
                # over-ordering is allowed upstream, so stock may go negative.
                stock_move.quantity = stock_move.product_uom_qty
                stock_move.picked = True
            pickings.with_context(
                skip_backorder=True,
                picking_ids_not_to_backorder=pickings.ids,
            ).button_validate()


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    cc_textile_small_bill_line_ids = fields.One2many(
        "cc.textile.small.bill.line",
        "sale_order_line_id",
        string="Small Bill Lines",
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
        "product_uom_qty",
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
                values = line._cc_textile_prepare_small_bill_line_values(line.order_id.cc_textile_small_bill_discount)
                small_bill_amount = values["small_bill_amount"]
            line.cc_textile_small_bill_amount = small_bill_amount

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        orders = lines.order_id.filtered("cc_textile_small_bill_discount")
        if orders and not self.env.context.get("cc_textile_skip_small_bill_sync"):
            orders._cc_textile_apply_small_bill_discount()
        return lines

    def write(self, vals):
        if "discount" in vals and not self.env.context.get("cc_textile_allow_small_bill_discount_sync"):
            locked_lines = self.filtered(
                lambda line: line.order_id.cc_textile_small_bill_discount
                and (line.order_id._cc_textile_has_invoice() or line.order_id._cc_textile_get_active_small_bills())
            )
            if locked_lines:
                raise UserError(_("You cannot change a small bill discount after a small bill or invoice exists."))
        result = super().write(vals)
        watched_fields = {"product_id", "product_uom_qty", "price_unit", "discount", "display_type", "is_downpayment"}
        if not self.env.context.get("cc_textile_skip_small_bill_sync") and watched_fields.intersection(vals):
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
        return self.price_unit * self.product_uom_qty

    def _cc_textile_prepare_small_bill_line_values(self, discount_percentage=None):
        self.ensure_one()
        percentage = self.discount if discount_percentage is None else discount_percentage
        original_amount = self.currency_id.round(self._cc_textile_get_original_subtotal())
        small_bill_amount = self.currency_id.round(original_amount * (percentage or 0.0) / 100.0)
        billed_amount = original_amount - small_bill_amount
        return {
            "sale_order_line_id": self.id,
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
            cc_textile_allow_small_bill_discount_sync=True,
            cc_textile_skip_small_bill_sync=True,
        ).write({"discount": discount})

    def _prepare_invoice_lines_vals_list(self, **optional_values):
        vals_list = super()._prepare_invoice_lines_vals_list(**optional_values)
        for vals in vals_list:
            vals["cc_textile_small_bill_amount"] = self.cc_textile_small_bill_amount
        return vals_list
