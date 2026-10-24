from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_compare, float_is_zero


class CcTextileAgent(models.Model):
    _name = "cc.textile.agent"
    _description = "Textile Agent"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "name"

    name = fields.Char(string="Agent Name", related="partner_id.display_name", store=True, readonly=True)
    partner_id = fields.Many2one(
        "res.partner",
        string="Agent",
        required=True,
        ondelete="restrict",
        tracking=True,
    )
    default_commission_percent = fields.Float(
        string="Default Commission (%)",
        default=2.0,
        tracking=True,
    )
    active = fields.Boolean(default=True)
    rule_ids = fields.One2many("cc.textile.agent.commission.rule", "agent_id", string="Commission Rules")
    commission_line_ids = fields.One2many("cc.textile.agent.commission.line", "agent_id", string="Commission Lines")
    payout_ids = fields.One2many("cc.textile.agent.commission.payout", "agent_id", string="Payouts")
    currency_id = fields.Many2one(
        "res.currency",
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    amount_expected = fields.Monetary(
        compute="_compute_commission_totals",
        currency_field="currency_id",
        string="Expected",
    )
    amount_to_pay = fields.Monetary(
        compute="_compute_commission_totals",
        currency_field="currency_id",
        string="Payable",
    )
    amount_paid = fields.Monetary(
        compute="_compute_commission_totals",
        currency_field="currency_id",
        string="Paid",
    )
    payout_count = fields.Integer(compute="_compute_commission_totals")

    _partner_uniq = models.Constraint("UNIQUE(partner_id)", "This partner is already configured as an agent.")

    @api.constrains("default_commission_percent")
    def _check_default_commission_percent(self):
        for agent in self:
            if agent.default_commission_percent < 0.0 or agent.default_commission_percent > 100.0:
                raise ValidationError(_("Default commission must be between 0 and 100."))

    @api.depends_context("company", "allowed_company_ids")
    def _compute_commission_totals(self):
        # An agent can work for several companies: totals cover the companies in use.
        companies = self.env.companies
        for agent in self:
            lines = agent.commission_line_ids.filtered(lambda line: line.company_id in companies)
            payouts = agent.payout_ids.filtered(lambda payout: payout.company_id in companies)
            agent.amount_expected = sum(lines.mapped("commission_amount"))
            agent.amount_to_pay = sum(lines.mapped("amount_payable_remaining"))
            agent.amount_paid = sum(payouts.payment_ids.filtered(lambda payment: payment.state == "active").mapped("amount"))
            agent.payout_count = len(payouts)

    def _cc_textile_rule_rate(self, partner, product):
        self.ensure_one()
        customer_type = partner.commercial_partner_id.cc_textile_customer_type_id or partner.cc_textile_customer_type_id
        product_template = product.product_tmpl_id
        categories = product.categ_id
        parent = product.categ_id.parent_id
        while parent:
            categories |= parent
            parent = parent.parent_id

        best_rule = self.env["cc.textile.agent.commission.rule"]
        best_key = (-1, -1, 0)
        for rule in self.rule_ids.filtered("active"):
            if rule.customer_type_id and rule.customer_type_id != customer_type:
                continue

            scope = 0
            if rule.product_id:
                if rule.product_id != product:
                    continue
                scope = 4
            elif rule.product_tmpl_id:
                if rule.product_tmpl_id != product_template:
                    continue
                scope = 3
            elif rule.categ_id:
                if rule.categ_id not in categories:
                    continue
                scope = 2
            elif rule.customer_type_id:
                scope = 1
            else:
                continue

            key = (scope, 1 if rule.customer_type_id else 0, -rule.sequence)
            if key > best_key:
                best_rule = rule
                best_key = key

        if best_rule:
            return best_rule.commission_percent, best_rule
        return self.default_commission_percent, self.env["cc.textile.agent.commission.rule"]

    def action_view_to_pay_commissions(self):
        self.ensure_one()
        return self._cc_textile_commission_lines_action(_("Payable Agent Commissions"), [("amount_payable_remaining", ">", 0)])

    def action_view_expected_commissions(self):
        self.ensure_one()
        return self._cc_textile_commission_lines_action(_("Expected Agent Commissions"), [])

    def action_view_paid_commissions(self):
        self.ensure_one()
        action = self.action_view_payouts()
        action["name"] = _("Agent Commission Payouts")
        action["domain"] = [("agent_id", "=", self.id), ("state", "in", ("partial", "paid"))]
        return action

    def action_view_payouts(self):
        self.ensure_one()
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_agent_commission.action_agent_commission_payouts")
        action["domain"] = [("agent_id", "=", self.id)]
        action["context"] = {"default_agent_id": self.id}
        return action

    def _cc_textile_commission_lines_action(self, name, extra_domain):
        action = self.env["ir.actions.actions"]._for_xml_id("cc_textile_agent_commission.action_agent_commission_lines")
        action["name"] = name
        action["domain"] = [("agent_id", "=", self.id)] + extra_domain
        action["context"] = {"search_default_group_order": 1}
        return action


class CcTextileAgentCommissionRule(models.Model):
    _name = "cc.textile.agent.commission.rule"
    _description = "Textile Agent Commission Rule"
    _order = "agent_id, sequence, id"

    agent_id = fields.Many2one("cc.textile.agent", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    customer_type_id = fields.Many2one("cc.textile.customer.type", string="Customer Type", ondelete="cascade")
    product_id = fields.Many2one("product.product", string="Product Variant", ondelete="cascade")
    product_tmpl_id = fields.Many2one("product.template", string="Product", ondelete="cascade")
    categ_id = fields.Many2one("product.category", string="Product Category", ondelete="cascade")
    commission_percent = fields.Float(string="Commission (%)", required=True)

    @api.constrains("commission_percent")
    def _check_commission_percent(self):
        for rule in self:
            if rule.commission_percent < 0.0 or rule.commission_percent > 100.0:
                raise ValidationError(_("Commission must be between 0 and 100."))

    @api.constrains("customer_type_id", "product_id", "product_tmpl_id", "categ_id")
    def _check_scope(self):
        for rule in self:
            if not (rule.customer_type_id or rule.product_id or rule.product_tmpl_id or rule.categ_id):
                raise ValidationError(_("Select a customer type, product, variant, or category for the commission rule."))
            product_scopes = [bool(rule.product_id), bool(rule.product_tmpl_id), bool(rule.categ_id)]
            if sum(product_scopes) > 1:
                raise ValidationError(_("Use only one product scope per commission rule."))


class CcTextileAgentCommissionLine(models.Model):
    _name = "cc.textile.agent.commission.line"
    _description = "Textile Agent Commission Line"
    _order = "source_date desc, id desc"

    agent_id = fields.Many2one("cc.textile.agent", required=True, ondelete="restrict", index=True)
    partner_id = fields.Many2one("res.partner", string="Customer", required=True, ondelete="restrict", index=True)
    customer_type_id = fields.Many2one("cc.textile.customer.type", string="Customer Type", ondelete="set null", index=True)
    sale_order_id = fields.Many2one("sale.order", string="Sale Order", ondelete="set null", index=True)
    sale_order_line_id = fields.Many2one("sale.order.line", string="Sale Order Line", ondelete="set null")
    product_id = fields.Many2one("product.product", string="Product", ondelete="restrict", index=True)
    product_tmpl_id = fields.Many2one(related="product_id.product_tmpl_id", store=True, readonly=True)
    categ_id = fields.Many2one(related="product_id.categ_id", store=True, readonly=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one("res.currency", required=True, default=lambda self: self.env.company.currency_id)
    source_type = fields.Selection(
        [
            ("invoice", "Invoice"),
            ("small_invoice", "Cash Bill"),
        ],
        required=True,
        index=True,
    )
    account_move_id = fields.Many2one("account.move", string="Invoice", ondelete="set null", index=True)
    account_move_line_id = fields.Many2one("account.move.line", string="Invoice Line", ondelete="set null", index=True)
    small_invoice_id = fields.Many2one("cc.textile.small.invoice", string="Cash Bill", ondelete="set null", index=True)
    small_invoice_line_id = fields.Many2one(
        "cc.textile.small.invoice.line",
        string="Small Invoice Line",
        ondelete="set null",
        index=True,
    )
    source_date = fields.Date(index=True)
    base_amount = fields.Monetary(required=True, currency_field="currency_id")
    base_amount_invoice = fields.Monetary(string="Invoice Base", currency_field="currency_id")
    base_amount_small = fields.Monetary(string="Small Bill Base", currency_field="currency_id")
    base_amount_taxed = fields.Monetary(string="Base With Tax", currency_field="currency_id")
    base_amount_received = fields.Monetary(
        compute="_compute_commission_amounts",
        store=True,
        currency_field="currency_id",
        string="Commission Base",
        help="Untaxed base actually collected: the billed base minus what the customer "
        "never paid (Discount / Kasar, payment write-offs, credit notes, cash-bill "
        "deductions), prorated by how much has come in. Once the bill is settled, "
        "commission is earned on this.",
    )
    amount_received = fields.Monetary(
        compute="_compute_commission_amounts",
        store=True,
        currency_field="currency_id",
        string="Received (with tax)",
        help="Money actually received for this line, tax included.",
    )
    invoice_received_ratio = fields.Float(string="Invoice Received Ratio", default=0.0)
    discount_amount = fields.Monetary(
        compute="_compute_commission_amounts",
        store=True,
        currency_field="currency_id",
        string="Discount",
        help="Part of the untaxed base the customer will never pay: Discount / Kasar, "
        "payment write-offs, credit notes and cash-bill deductions given at settlement.",
    )
    discount_percent = fields.Float(
        compute="_compute_commission_amounts",
        store=True,
        string="Discount (%)",
        digits=(16, 2),
        aggregator="avg",
    )
    commission_percent = fields.Float(string="Commission (%)", required=True)
    commission_rule_id = fields.Many2one("cc.textile.agent.commission.rule", string="Applied Rule", readonly=True)
    commission_amount = fields.Monetary(
        compute="_compute_commission_amounts",
        store=True,
        currency_field="currency_id",
        string="Commission",
        help="Before settlement: the expected commission on the full billed base. "
        "Once the bill is fully settled: the final commission on the received base "
        "(the billed base minus the discount).",
    )
    invoice_paid_ratio = fields.Float(string="Invoice Paid Ratio", default=0.0)
    small_paid_ratio = fields.Float(string="Small Bill Paid Ratio", default=0.0)
    invoice_discount_ratio = fields.Float(string="Invoice Discount Ratio", default=0.0)
    small_discount_ratio = fields.Float(string="Small Bill Discount Ratio", default=0.0)
    commission_payable = fields.Monetary(
        compute="_compute_commission_amounts",
        store=True,
        currency_field="currency_id",
        string="Payable Commission",
        help="Commission can only be paid out once the invoice and its cash bill are "
        "fully settled. Partly paid bills earn nothing yet.",
    )
    allocation_ids = fields.One2many(
        "cc.textile.agent.commission.payout.line",
        "commission_line_id",
        string="Payout Allocations",
    )
    amount_allocated = fields.Monetary(
        compute="_compute_reporting_amounts",
        store=True,
        currency_field="currency_id",
        string="Allocated Commission",
    )
    amount_paid = fields.Monetary(
        compute="_compute_reporting_amounts",
        store=True,
        currency_field="currency_id",
        string="Paid Commission",
    )
    amount_pending = fields.Monetary(
        compute="_compute_reporting_amounts",
        store=True,
        currency_field="currency_id",
        string="Pending Commission",
    )
    amount_in_payout = fields.Monetary(
        compute="_compute_reporting_amounts",
        store=True,
        currency_field="currency_id",
        string="In Payout Commission",
    )
    amount_payable_remaining = fields.Monetary(
        compute="_compute_reporting_amounts",
        store=True,
        currency_field="currency_id",
        string="Payable Remaining",
    )
    payout_status = fields.Selection(
        [
            ("none", "Not Allocated"),
            ("partial", "Partially Allocated"),
            ("allocated", "Fully Allocated"),
            ("paid", "Paid"),
        ],
        compute="_compute_reporting_amounts",
        store=True,
        string="Payout Status",
    )
    invoice_date_due = fields.Date(related="account_move_id.invoice_date_due", store=True, string="Due Date")
    last_payment_date = fields.Date(string="Last Payment Date")
    payment_completed = fields.Boolean(
        string="Settled",
        help="The invoice and its cash bill are fully settled (paid, or closed with a "
        "discount). Commission is only payable from then on.",
    )
    days_overdue = fields.Integer(
        compute="_compute_days_overdue",
        search="_search_days_overdue",
        string="Days Overdue",
    )
    payment_snapshot_ids = fields.Many2many(
        "cc.textile.agent.commission.line.payment",
        compute="_compute_payment_snapshot_ids",
        string="Customer Payments",
    )

    _account_move_line_uniq = models.Constraint(
        "UNIQUE(source_type, account_move_line_id)",
        "A commission line already exists for this invoice line.",
    )
    _small_invoice_line_uniq = models.Constraint(
        "UNIQUE(small_invoice_line_id)",
        "A commission line already exists for this small invoice line.",
    )

    @api.depends(
        "base_amount",
        "base_amount_invoice",
        "base_amount_small",
        "invoice_paid_ratio",
        "small_paid_ratio",
        "invoice_discount_ratio",
        "small_discount_ratio",
        "invoice_received_ratio",
        "base_amount_taxed",
        "commission_percent",
        "payment_completed",
    )
    def _compute_commission_amounts(self):
        """Commission is earned only once a bill is fully settled, and then on the
        money actually received.

        Example: 10,000 billed, 9,000 received. While 1,000 is still open nothing is
        payable. Once the 1,000 is settled as Discount / Kasar, the discount shows
        1,000 (10%) and commission is paid on 9,000.
        """
        for line in self:
            currency = line.currency_id
            split = line.base_amount_invoice or line.base_amount_small
            if split:
                received = (
                    line.base_amount_invoice * line.invoice_paid_ratio
                    + line.base_amount_small * line.small_paid_ratio
                )
                discount = (
                    line.base_amount_invoice * line.invoice_discount_ratio
                    + line.base_amount_small * line.small_discount_ratio
                )
            else:
                # Lines predating the base split (or created manually) only carry base_amount.
                received = line.base_amount * line.invoice_paid_ratio
                discount = line.base_amount * line.invoice_discount_ratio
            received = min(currency.round(received), line.base_amount)
            discount = min(max(currency.round(discount), 0.0), line.base_amount)
            line.base_amount_received = received
            if line.source_type == "small_invoice":
                # Cash bills carry no tax: received with tax = received base.
                line.amount_received = currency.round(line.base_amount_small * line.small_paid_ratio)
            else:
                line.amount_received = currency.round(line.base_amount_taxed * line.invoice_received_ratio)
            line.discount_amount = discount
            line.discount_percent = discount / line.base_amount * 100.0 if line.base_amount else 0.0
            if line.payment_completed:
                line.commission_amount = currency.round(received * line.commission_percent / 100.0)
                line.commission_payable = line.commission_amount
            else:
                line.commission_amount = currency.round(line.base_amount * line.commission_percent / 100.0)
                line.commission_payable = 0.0

    @api.depends(
        "commission_amount",
        "commission_payable",
        "allocation_ids.amount",
        "allocation_ids.payout_state",
    )
    def _compute_reporting_amounts(self):
        for line in self:
            active = line.allocation_ids.filtered(lambda alloc: alloc.payout_state != "cancelled")
            paid = sum(active.filtered(lambda alloc: alloc.payout_state == "paid").mapped("amount"))
            in_payout = sum(
                active.filtered(lambda alloc: alloc.payout_state in ("draft", "confirmed", "partial")).mapped("amount")
            )
            allocated = paid + in_payout
            line.amount_paid = paid
            line.amount_in_payout = in_payout
            line.amount_allocated = allocated
            line.amount_pending = line.commission_amount - paid
            line.amount_payable_remaining = line.commission_payable - allocated
            rounding = line.currency_id.rounding or 0.01
            if active and float_compare(paid, line.commission_amount, precision_rounding=rounding) >= 0:
                line.payout_status = "paid"
            elif active and float_compare(allocated, line.commission_amount, precision_rounding=rounding) >= 0:
                line.payout_status = "allocated"
            elif active:
                line.payout_status = "partial"
            else:
                line.payout_status = "none"

    @api.depends("invoice_date_due", "last_payment_date", "payment_completed")
    def _compute_days_overdue(self):
        today = fields.Date.context_today(self)
        for line in self:
            if not line.invoice_date_due:
                line.days_overdue = 0
            elif line.payment_completed and line.last_payment_date:
                line.days_overdue = max((line.last_payment_date - line.invoice_date_due).days, 0)
            else:
                line.days_overdue = max((today - line.invoice_date_due).days, 0)

    def _search_days_overdue(self, operator, value):
        # Only open (not fully paid) lines can be matched by threshold: overdue by
        # more than N days means the due date passed more than N days ago.
        if operator not in (">", ">=") or not isinstance(value, int) or value < 0:
            raise UserError(_("Days overdue can only be filtered with a positive threshold."))
        offset = value if operator == ">" else max(value - 1, 0)
        cutoff = fields.Date.subtract(fields.Date.context_today(self), days=offset)
        return [
            ("payment_completed", "=", False),
            ("invoice_date_due", "!=", False),
            ("invoice_date_due", "<", fields.Date.to_string(cutoff)),
        ]

    def _compute_payment_snapshot_ids(self):
        snapshot_model = self.env["cc.textile.agent.commission.line.payment"]
        for line in self:
            if line.source_type == "small_invoice" and line.small_invoice_id:
                line.payment_snapshot_ids = snapshot_model.search([
                    ("small_invoice_id", "=", line.small_invoice_id.id),
                    ("payment_source", "=", "small_invoice"),
                ])
            elif line.account_move_id:
                line.payment_snapshot_ids = snapshot_model.search([
                    ("account_move_id", "=", line.account_move_id.id),
                    ("payment_source", "=", "invoice"),
                ])
            else:
                line.payment_snapshot_ids = snapshot_model

    @api.model
    def _cc_textile_drop_or_freeze(self, lines):
        """Delete lines whose source went away; keep (with nothing payable) the
        ones already in a payout, so the payout history stays intact."""
        deletable = lines.filtered(lambda line: not line._cc_textile_has_active_allocations())
        deletable.unlink()
        survivors = lines - deletable
        if survivors:
            survivors.write({
                **self._cc_textile_zero_ratios(),
                "last_payment_date": False,
                "payment_completed": False,
            })

    @api.model
    def _cc_textile_upsert(self, existing, values):
        if existing and existing._cc_textile_has_active_allocations():
            existing.with_context(cc_textile_commission_sync=True).write(
                self._cc_textile_payment_driven_values(existing, values)
            )
        elif existing:
            existing.write(values)
        else:
            self.sudo().create(values)

    def _cc_textile_has_active_allocations(self):
        self.ensure_one()
        return any(alloc.payout_state != "cancelled" for alloc in self.allocation_ids)

    def write(self, vals):
        protected = {"base_amount", "base_amount_invoice", "base_amount_small", "commission_percent", "agent_id"}
        if protected.intersection(vals) and not self.env.context.get("cc_textile_commission_sync"):
            locked = self.filtered(
                lambda line: any(
                    alloc.payout_state not in ("draft", "cancelled") for alloc in line.allocation_ids
                )
            )
            if locked:
                raise UserError(_("Commission lines with confirmed payout allocations can no longer be changed."))
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda line: line._cc_textile_has_active_allocations()):
            raise UserError(_("Commission lines allocated to a payout cannot be deleted."))
        # Allocations from cancelled payouts would block the deletion at database
        # level (restrict); they carry no value anymore, so drop them along.
        self.allocation_ids.with_context(cc_textile_force_allocation_unlink=True).sudo().unlink()
        return super().unlink()

    @api.model
    def action_refresh_commission_lines(self):
        # Lines are looked up in sudo; keep to the companies selected in the
        # switcher, or the sync would read invoices of companies not selected.
        company_domain = [] if self.env.su else [("company_id", "in", self.env.companies.ids)]
        existing_invoice_moves = self.sudo().search([
            ("source_type", "=", "invoice"),
            ("account_move_id", "!=", False),
            *company_domain,
        ]).account_move_id
        invoice_moves = self.env["account.move"].search([
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("commercial_partner_id.cc_textile_agent_id", "!=", False),
        ]) | existing_invoice_moves
        self._sync_from_account_moves(invoice_moves)

        existing_small_invoices = self.sudo().search([
            ("source_type", "=", "small_invoice"),
            ("small_invoice_id", "!=", False),
            *company_domain,
        ]).small_invoice_id
        small_invoices = self.env["cc.textile.small.invoice"].search([
            ("state", "in", ("confirmed", "done")),
        ]) | existing_small_invoices
        self._sync_from_small_invoices(small_invoices)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Agent Commissions"),
                "message": _("Commission lines refreshed."),
                "type": "success",
            },
        }

    @api.model
    def _sync_from_account_moves(self, moves):
        """Invoice commission lines: the invoice (WT) part only. Each linked cash
        bill gets its own lines and is settled and paid out on its own."""
        snapshot_model = self.env["cc.textile.agent.commission.line.payment"].sudo()
        for move in moves:
            existing = self.sudo().search([
                ("account_move_id", "=", move.id),
                ("source_type", "=", "invoice"),
            ])
            if not self._cc_textile_commission_sources_ready(move):
                self._cc_textile_drop_or_freeze(existing)
                snapshot_model.search([("account_move_id", "=", move.id)]).unlink()
                continue

            values_common = {
                "invoice_paid_ratio": self._cc_textile_invoice_paid_ratio(move),
                "invoice_discount_ratio": self._cc_textile_invoice_discount_ratio(move),
                "invoice_received_ratio": self._cc_textile_invoice_received_ratio(move),
            }
            valid_source_ids = set()
            # Lines typed in by hand without a product earn commission too, at
            # the agent's rate for the customer (product rules cannot apply).
            invoice_lines = move.invoice_line_ids.filtered(
                lambda line: line.display_type in (False, "product")
            )
            for invoice_line in invoice_lines:
                values = self._prepare_account_move_line_values(invoice_line, values_common["invoice_paid_ratio"])
                if not values:
                    continue
                values.update(values_common)
                valid_source_ids.add(invoice_line.id)
                line = existing.filtered(lambda row: row.account_move_line_id == invoice_line)[:1]
                self._cc_textile_upsert(line, values)

            self._cc_textile_drop_or_freeze(
                existing.filtered(lambda line: line.account_move_line_id.id not in valid_source_ids).exists()
            )

            snapshots = self._cc_textile_rebuild_payment_snapshot(move)
            payment_dates = [
                row.date for row in snapshots
                if row.payment_source == "invoice" and row.date and not row.is_refund and not row.is_deduction
            ]
            move_lines = self.sudo().search([
                ("account_move_id", "=", move.id),
                ("source_type", "=", "invoice"),
            ])
            if move_lines:
                move_lines.write({
                    "last_payment_date": max(payment_dates) if payment_dates else False,
                    "payment_completed": move.payment_state in self._cc_textile_commission_invoice_payment_states(),
                })
        self._cc_textile_sync_small_invoice_lines(moves.cc_textile_small_invoice_ids)

    @api.model
    def _cc_textile_payment_driven_values(self, line, values):
        # Once money moved (active allocations), the base and rate stay frozen;
        # only payment progress may still update. Backfill the base split when the
        # line predates it and the recomputed parts still match the frozen base.
        payment_values = {
            key: values[key]
            for key in self._cc_textile_zero_ratios()
            if key in values
        }
        if (
            not line.base_amount_invoice
            and not line.base_amount_small
            and not line.currency_id.compare_amounts(
                values.get("base_amount_invoice", 0.0) + values.get("base_amount_small", 0.0),
                line.base_amount,
            )
        ):
            for key in ("base_amount_invoice", "base_amount_small", "base_amount_taxed"):
                if key in values:
                    payment_values[key] = values[key]
        return payment_values

    @api.model
    def _cc_textile_rebuild_payment_snapshot(self, move):
        snapshot_model = self.env["cc.textile.agent.commission.line.payment"].sudo()
        snapshot_model.search([("account_move_id", "=", move.id)]).unlink()
        due_date = move.invoice_date_due
        rounding = move.currency_id.rounding
        rows = []
        for partial_data in move._get_all_reconciled_invoice_partials():
            if partial_data.get("is_exchange"):
                continue
            aml = partial_data["aml"]
            counterpart_move = aml.move_id
            date = aml.date
            amount = partial_data["amount"]
            cash = amount * self._cc_textile_counterpart_cash_share(aml)
            rows.append({
                "account_move_id": move.id,
                "payment_source": "invoice",
                "partial_reconcile_id": partial_data["partial_id"],
                "account_payment_id": aml.payment_id.id,
                "counterpart_move_id": counterpart_move.id,
                "date": date,
                "amount_matched": cash,
                "amount_deduction": amount - cash,
                "is_deduction": float_is_zero(cash, precision_rounding=rounding),
                "is_refund": counterpart_move.move_type == "out_refund",
                "days_late": max((date - due_date).days, 0) if due_date and date else 0,
                "reference": counterpart_move.name or aml.name,
            })
        # Payments matched without a journal entry never create partial reconciles.
        for payment in move.matched_payment_ids.filtered(
            lambda payment: not payment.move_id and payment.state in ("in_process", "paid")
        ):
            rows.append({
                "account_move_id": move.id,
                "payment_source": "invoice",
                "account_payment_id": payment.id,
                "date": payment.date,
                "amount_matched": payment.amount,
                "is_refund": False,
                "days_late": max((payment.date - due_date).days, 0) if due_date and payment.date else 0,
                "reference": payment.name or payment.memo,
            })
        for small_invoice in self._cc_textile_active_small_invoices(move):
            for payment in small_invoice.payment_ids.filtered(lambda payment: payment.state == "active"):
                rows.append({
                    "account_move_id": move.id,
                    "payment_source": "small_invoice",
                    "small_invoice_id": small_invoice.id,
                    "small_invoice_payment_id": payment.id,
                    "date": payment.date,
                    "amount_matched": payment.amount,
                    "amount_deduction": payment.deduction_total,
                    "is_deduction": float_is_zero(payment.amount, precision_rounding=rounding),
                    "is_refund": False,
                    "days_late": max((payment.date - due_date).days, 0) if due_date and payment.date else 0,
                    "reference": payment.reference or small_invoice.name,
                })
        return snapshot_model.create(rows) if rows else snapshot_model

    @api.model
    def _cc_textile_active_small_invoices(self, move):
        return move.cc_textile_small_invoice_ids.filtered(lambda invoice: invoice.state in ("confirmed", "done"))

    @api.model
    def _cc_textile_commission_invoice_payment_states(self):
        paid_state = self.env["account.move"]._get_invoice_in_payment_state()
        states = ["paid"]
        if paid_state and paid_state not in states:
            states.append(paid_state)
        return tuple(states)

    @api.model
    def _cc_textile_commission_sources_ready(self, move):
        return move.move_type == "out_invoice" and move.state == "posted"

    @api.model
    def _cc_textile_counterpart_cash_share(self, aml):
        """Share of a reconciled counterpart line that is money actually received.

        Credit notes and miscellaneous entries reconciled against the invoice (the
        Discount / Kasar entry booked by ``cc_textile_payment_discount``, manual
        credits) close the balance without any cash coming in. A payment registered
        with "Mark as fully paid" carries its write-off inside its own entry: the
        receivable counterpart covers cash + write-off, and only ``payment.amount``
        is real money.
        """
        counterpart_move = aml.move_id
        if counterpart_move.move_type in ("out_refund", "in_refund"):
            return 0.0
        payment = aml.payment_id
        if payment:
            receivable_total = abs(aml.amount_currency) or abs(aml.balance)
            if not receivable_total:
                return 0.0
            return min(max(abs(payment.amount) / receivable_total, 0.0), 1.0)
        if counterpart_move.journal_id.type in ("bank", "cash"):
            return 1.0
        return 0.0

    @api.model
    def _cc_textile_invoice_settlement(self, move):
        """``(cash_received, deducted, deducted_base)`` for a customer invoice, in
        move currency.

        ``deducted`` is everything that settled the invoice without money changing
        hands — Discount / Kasar, payment write-offs, credit notes. ``deducted_base``
        is the part of it that comes off the untaxed base: a credit note also
        reverses its tax, so only its untaxed share counts; a Kasar or write-off
        leaves the tax owed in full, so all of it comes off the base.

        Example: 10,000 + 5% tax = 10,500; a 5% credit note of 525 (500 + 25 tax)
        and 9,975 received. deducted = 525, deducted_base = 500.
        """
        cash = 0.0
        deducted = 0.0
        deducted_base = 0.0
        for partial_data in move._get_all_reconciled_invoice_partials():
            if partial_data.get("is_exchange"):
                continue
            amount = partial_data["amount"]
            aml = partial_data["aml"]
            cash_share = self._cc_textile_counterpart_cash_share(aml)
            cash += amount * cash_share
            deduction = amount * (1.0 - cash_share)
            deducted += deduction
            deducted_base += deduction * self._cc_textile_counterpart_base_share(aml)
        # Payments matched without a journal entry never create partial reconciles.
        for payment in move.matched_payment_ids.filtered(
            lambda payment: not payment.move_id and payment.state in ("in_process", "paid")
        ):
            cash += payment.amount
        return cash, deducted, deducted_base

    @api.model
    def _cc_textile_counterpart_base_share(self, aml):
        """Untaxed share of a deduction: a credit note's untaxed / total, else all of it."""
        refund = aml.move_id
        if refund.move_type == "out_refund" and not refund.currency_id.is_zero(refund.amount_total):
            return min(max(refund.amount_untaxed / refund.amount_total, 0.0), 1.0)
        return 1.0

    @api.model
    def _cc_textile_invoice_received_ratio(self, move):
        """Money received / invoice total (with tax)."""
        if move.payment_state == "reversed" or move.currency_id.is_zero(move.amount_total):
            return 0.0
        cash = self._cc_textile_invoice_settlement(move)[0]
        return min(max(cash / move.amount_total, 0.0), 1.0)

    @api.model
    def _cc_textile_invoice_paid_ratio(self, move):
        """Share of the invoice's *untaxed* base that was actually collected.

        Two things never earn commission: the tax (it is passed straight on to the
        government) and whatever the customer never paid — a Discount / Kasar, a
        payment write-off, a credit note. So the deduction is carved out of the
        untaxed base first, and what is left is released as the cash comes in.

        Example: 1000 goods + 50 tax = 1050 billed, 100 kasar given, 950 received.
        The commission base is 1000 - 100 = 900 (ratio 0.9); the 50 tax never counts.

        Credit note example: 10,000 + 5% tax = 10,500; a 5% credit note (500 + 25
        tax), 9,975 received. The commission base is 10,000 - 500 = 9,500.
        """
        if move.payment_state == "reversed":
            return 0.0
        currency = move.currency_id
        total = move.amount_total
        untaxed = move.amount_untaxed
        if currency.is_zero(total):
            return 1.0
        if currency.is_zero(untaxed):
            return 0.0
        cash, deducted, deducted_base = self._cc_textile_invoice_settlement(move)
        deduction = min(max(deducted_base, 0.0), untaxed)
        # Cash still expected once the deduction is granted; reaching it means the
        # customer has paid everything they will ever pay on this bill.
        cash_target = total - deducted
        if currency.compare_amounts(cash_target, 0.0) <= 0:
            cash_ratio = 0.0
        elif currency.compare_amounts(cash, cash_target) >= 0:
            cash_ratio = 1.0
        else:
            cash_ratio = max(cash / cash_target, 0.0)
        return min(max((untaxed - deduction) / untaxed * cash_ratio, 0.0), 1.0)

    @api.model
    def _cc_textile_zero_ratios(self):
        return {
            "invoice_paid_ratio": 0.0,
            "small_paid_ratio": 0.0,
            "invoice_discount_ratio": 0.0,
            "small_discount_ratio": 0.0,
            "invoice_received_ratio": 0.0,
        }

    @api.model
    def _cc_textile_invoice_discount_ratio(self, move):
        """Share of the invoice's untaxed base settled without money: Discount /
        Kasar, payment write-offs, credit notes. Same carve-out as the paid ratio."""
        if move.payment_state == "reversed":
            return 0.0
        untaxed = move.amount_untaxed
        if move.currency_id.is_zero(untaxed):
            return 0.0
        deducted_base = self._cc_textile_invoice_settlement(move)[2]
        return min(max(deducted_base, 0.0), untaxed) / untaxed

    @api.model
    def _cc_textile_small_discount_ratio(self, small_invoice):
        """Share of a cash bill closed by deductions (aadat, hamali, discount...)."""
        if not small_invoice.total_amount:
            return 0.0
        return min(max(small_invoice.deduction_amount / small_invoice.total_amount, 0.0), 1.0)

    @api.model
    def _cc_textile_small_cash_ratio(self, small_invoice):
        """Share of a cash bill actually received in cash.

        ``paid_amount`` counts money in only: the deductions recorded on the
        payments (aadat, hamali, discount...) settle the bill — it flips to
        "paid" — but they were never collected, so they earn no commission.
        """
        if not small_invoice.total_amount:
            return 1.0
        return min(max(small_invoice.paid_amount / small_invoice.total_amount, 0.0), 1.0)

    @api.model
    def _cc_textile_commission_agent_and_partner(self, invoice_line, partner):
        """Resolve ``(agent, commission_partner)`` for a customer invoice line.

        Base behaviour: the agent is the one linked to the billing (commercial)
        partner, and that same partner scopes the commission (rate + customer type).
        Bridge modules may override to source the agent elsewhere — e.g. from the
        sale order's Agent field when the bill is raised on the agent while the goods
        ship to a buyer.
        """
        return partner.cc_textile_agent_id, partner

    @api.model
    def _cc_textile_commission_agent_and_partner_for_order(self, order, partner):
        """Same contract as ``_cc_textile_commission_agent_and_partner`` but
        resolved from a sale order — used for standalone cash bills (full cash
        orders), which have no invoice line to start from."""
        return partner.cc_textile_agent_id, partner

    @api.model
    def _prepare_account_move_line_values(self, invoice_line, invoice_paid_ratio):
        move = invoice_line.move_id
        partner = move.commercial_partner_id or move.partner_id
        agent, commission_partner = self._cc_textile_commission_agent_and_partner(invoice_line, partner)
        if not agent:
            return False
        rate, rule = agent._cc_textile_rule_rate(commission_partner, invoice_line.product_id)
        if float_is_zero(rate, precision_digits=2):
            return False
        base_amount_invoice = invoice_line.price_subtotal
        if float_is_zero(base_amount_invoice, precision_rounding=invoice_line.currency_id.rounding):
            return False
        sale_line = invoice_line.sale_line_ids[:1]
        return {
            "agent_id": agent.id,
            "partner_id": commission_partner.id,
            "customer_type_id": commission_partner.cc_textile_customer_type_id.id,
            "sale_order_id": sale_line.order_id.id if sale_line else False,
            "sale_order_line_id": sale_line.id,
            "product_id": invoice_line.product_id.id,
            "company_id": move.company_id.id,
            "currency_id": move.currency_id.id,
            "source_type": "invoice",
            "account_move_id": move.id,
            "account_move_line_id": invoice_line.id,
            "small_invoice_id": False,
            "small_invoice_line_id": False,
            "source_date": move.invoice_date or move.date,
            "base_amount": base_amount_invoice,
            "base_amount_invoice": base_amount_invoice,
            "base_amount_small": 0.0,
            "base_amount_taxed": invoice_line.price_total,
            "invoice_paid_ratio": invoice_paid_ratio,
            "small_paid_ratio": 0.0,
            "small_discount_ratio": 0.0,
            "commission_percent": rate,
            "commission_rule_id": rule.id or False,
        }

    @api.model
    def _sync_from_small_invoices(self, invoices):
        move_backed = invoices.filtered("account_move_id")
        if move_backed:
            # Also refreshes the invoice's payment snapshot, which lists the cash
            # bill payments; the invoice sync then syncs these cash bills.
            self._sync_from_account_moves(move_backed.account_move_id)
        self._cc_textile_sync_small_invoice_lines(invoices - move_backed)

    # ------------------------------------------------------------------
    # Cash bills (small invoices): their own commission lines, whether they
    # belong to an invoice (WT + CH) or stand alone (full cash orders).
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_small_invoice_ready(self, small_invoice):
        if small_invoice.state not in ("confirmed", "done"):
            return False
        move = small_invoice.account_move_id
        return not move or self._cc_textile_commission_sources_ready(move)

    @api.model
    def _prepare_small_invoice_line_values(self, small_line, small_paid_ratio):
        small_invoice = small_line.small_invoice_id
        move = small_invoice.account_move_id
        partner = (
            move.commercial_partner_id
            or small_invoice.partner_id.commercial_partner_id
            or small_invoice.partner_id
        )
        if small_line.account_move_line_id:
            # Same agent and scope as the invoice line this cash bill splits from.
            agent, commission_partner = self._cc_textile_commission_agent_and_partner(
                small_line.account_move_line_id, partner
            )
        else:
            agent, commission_partner = self._cc_textile_commission_agent_and_partner_for_order(
                small_invoice.sale_order_id, partner
            )
        if not agent:
            return False
        rate, rule = agent._cc_textile_rule_rate(commission_partner, small_line.product_id)
        if float_is_zero(rate, precision_digits=2):
            return False
        base_amount_small = small_line.small_bill_amount
        rounding = small_invoice.currency_id.rounding or 0.01
        if float_is_zero(base_amount_small, precision_rounding=rounding):
            return False
        sale_line = small_line.sale_order_line_id or small_line.account_move_line_id.sale_line_ids[:1]
        return {
            "agent_id": agent.id,
            "partner_id": commission_partner.id,
            "customer_type_id": commission_partner.cc_textile_customer_type_id.id,
            "sale_order_id": small_invoice.sale_order_id.id or sale_line.order_id.id,
            "sale_order_line_id": sale_line.id,
            "product_id": small_line.product_id.id,
            "company_id": small_invoice.company_id.id,
            "currency_id": small_invoice.currency_id.id,
            "source_type": "small_invoice",
            # Kept for reference only (the invoice this cash bill belongs to).
            "account_move_id": move.id,
            "account_move_line_id": False,
            "small_invoice_id": small_invoice.id,
            "small_invoice_line_id": small_line.id,
            "source_date": small_invoice.invoice_date,
            "base_amount": base_amount_small,
            "base_amount_invoice": 0.0,
            "base_amount_small": base_amount_small,
            "base_amount_taxed": base_amount_small,
            "invoice_paid_ratio": 0.0,
            "invoice_discount_ratio": 0.0,
            "small_paid_ratio": small_paid_ratio,
            "small_discount_ratio": self._cc_textile_small_discount_ratio(small_invoice),
            "commission_percent": rate,
            "commission_rule_id": rule.id or False,
        }

    @api.model
    def _cc_textile_sync_small_invoice_lines(self, invoices):
        for small_invoice in invoices:
            existing = self.sudo().search([
                ("small_invoice_id", "=", small_invoice.id),
                ("source_type", "=", "small_invoice"),
            ])
            if not self._cc_textile_small_invoice_ready(small_invoice):
                self._cc_textile_drop_or_freeze(existing)
                if not small_invoice.account_move_id:
                    self._cc_textile_standalone_snapshots(small_invoice).unlink()
                continue

            small_paid_ratio = self._cc_textile_small_cash_ratio(small_invoice)
            valid_source_ids = set()
            for small_line in small_invoice.line_ids.filtered("product_id"):
                values = self._prepare_small_invoice_line_values(small_line, small_paid_ratio)
                if not values:
                    continue
                valid_source_ids.add(small_line.id)
                line = existing.filtered(lambda row: row.small_invoice_line_id == small_line)[:1]
                self._cc_textile_upsert(line, values)

            self._cc_textile_drop_or_freeze(
                existing.filtered(lambda line: line.small_invoice_line_id.id not in valid_source_ids).exists()
            )

            if not small_invoice.account_move_id:
                # Invoice-backed cash bills are listed in the invoice's snapshot.
                self._cc_textile_rebuild_standalone_payment_snapshot(small_invoice)
            payment_dates = [
                payment.date
                for payment in small_invoice.payment_ids
                if payment.state == "active" and payment.date
                and not float_is_zero(payment.amount, precision_rounding=small_invoice.currency_id.rounding)
            ]
            lines = self.sudo().search([
                ("small_invoice_id", "=", small_invoice.id),
                ("source_type", "=", "small_invoice"),
            ])
            if lines:
                lines.write({
                    "last_payment_date": max(payment_dates) if payment_dates else False,
                    "payment_completed": small_invoice.payment_state == "paid",
                })

    @api.model
    def _cc_textile_standalone_snapshots(self, small_invoice):
        return self.env["cc.textile.agent.commission.line.payment"].sudo().search([
            ("small_invoice_id", "=", small_invoice.id),
            ("account_move_id", "=", False),
        ])

    @api.model
    def _cc_textile_rebuild_standalone_payment_snapshot(self, small_invoice):
        snapshot_model = self.env["cc.textile.agent.commission.line.payment"].sudo()
        self._cc_textile_standalone_snapshots(small_invoice).unlink()
        rounding = small_invoice.currency_id.rounding
        rows = []
        for payment in small_invoice.payment_ids.filtered(lambda payment: payment.state == "active"):
            rows.append({
                "payment_source": "small_invoice",
                "small_invoice_id": small_invoice.id,
                "small_invoice_payment_id": payment.id,
                "date": payment.date,
                "amount_matched": payment.amount,
                "amount_deduction": payment.deduction_total,
                "is_deduction": float_is_zero(payment.amount, precision_rounding=rounding),
                "is_refund": False,
                "days_late": 0,
                "reference": payment.reference or small_invoice.name,
            })
        return snapshot_model.create(rows) if rows else snapshot_model


class CcTextileAgentCommissionLinePayment(models.Model):
    _name = "cc.textile.agent.commission.line.payment"
    _description = "Textile Agent Commission Customer Payment"
    _order = "date, id"

    account_move_id = fields.Many2one("account.move", string="Invoice", ondelete="cascade", index=True)
    # Distinct compute methods on purpose: company_id is stored, currency_id is
    # not, and Odoo warns when fields with different store/sudo semantics share
    # one compute method.
    company_id = fields.Many2one(
        "res.company",
        compute="_compute_company_id",
        store=True,
        readonly=True,
    )
    currency_id = fields.Many2one(
        "res.currency",
        compute="_compute_currency_id",
        readonly=True,
    )
    payment_source = fields.Selection(
        [
            ("invoice", "Invoice"),
            ("small_invoice", "Small Invoice"),
        ],
        required=True,
        default="invoice",
    )
    partial_reconcile_id = fields.Many2one("account.partial.reconcile", ondelete="set null")
    account_payment_id = fields.Many2one("account.payment", string="Payment", ondelete="set null")
    counterpart_move_id = fields.Many2one("account.move", string="Payment Entry", ondelete="set null")
    small_invoice_id = fields.Many2one("cc.textile.small.invoice", string="Small Invoice", ondelete="set null")
    small_invoice_payment_id = fields.Many2one(
        "cc.textile.small.invoice.payment",
        string="Small Invoice Payment",
        ondelete="set null",
    )
    date = fields.Date(string="Payment Date")
    amount_matched = fields.Monetary(
        string="Received",
        currency_field="currency_id",
        help="Money actually collected — write-offs and discounts are excluded.",
    )
    amount_deduction = fields.Monetary(
        string="Deduction",
        currency_field="currency_id",
        help="Part of the balance settled without cash: Discount / Kasar, payment "
        "write-off, credit note, or a cash-bill deduction (aadat, hamali...).",
    )
    is_deduction = fields.Boolean(
        string="Deduction Only",
        help="This entry closed part of the bill without any money coming in.",
    )
    is_refund = fields.Boolean(string="Refund")
    days_late = fields.Integer(string="Days Late")
    reference = fields.Char()

    @api.depends("account_move_id.company_id", "small_invoice_id.company_id")
    def _compute_company_id(self):
        # Standalone cash-bill snapshots carry no account_move — fall back to
        # the small invoice for company and currency.
        for snapshot in self:
            source = snapshot.account_move_id or snapshot.small_invoice_id
            snapshot.company_id = source.company_id

    @api.depends("account_move_id.currency_id", "small_invoice_id.currency_id")
    def _compute_currency_id(self):
        for snapshot in self:
            source = snapshot.account_move_id or snapshot.small_invoice_id
            snapshot.currency_id = source.currency_id


class CcTextileAgentCommissionPayoutLine(models.Model):
    _name = "cc.textile.agent.commission.payout.line"
    _description = "Textile Agent Commission Payout Line"
    _order = "payout_id desc, id"

    payout_id = fields.Many2one("cc.textile.agent.commission.payout", required=True, ondelete="cascade", index=True)
    commission_line_id = fields.Many2one(
        "cc.textile.agent.commission.line",
        string="Commission Line",
        required=True,
        ondelete="restrict",
        index=True,
    )
    amount = fields.Monetary(required=True, currency_field="currency_id")
    payout_state = fields.Selection(related="payout_id.state", store=True, string="Payout Status", readonly=True)
    agent_id = fields.Many2one(related="payout_id.agent_id", store=True, readonly=True)
    company_id = fields.Many2one(related="payout_id.company_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="payout_id.currency_id", readonly=True)
    date = fields.Date(related="payout_id.date", store=True, readonly=True)
    partner_id = fields.Many2one(related="commission_line_id.partner_id", readonly=True)
    product_id = fields.Many2one(related="commission_line_id.product_id", readonly=True)
    account_move_id = fields.Many2one(related="commission_line_id.account_move_id", readonly=True)
    small_invoice_id = fields.Many2one(related="commission_line_id.small_invoice_id", readonly=True)
    sale_order_id = fields.Many2one(related="commission_line_id.sale_order_id", readonly=True)
    source_date = fields.Date(related="commission_line_id.source_date", readonly=True)
    commission_amount = fields.Monetary(related="commission_line_id.commission_amount", readonly=True)
    commission_payable = fields.Monetary(related="commission_line_id.commission_payable", readonly=True)

    _payout_line_uniq = models.Constraint(
        "UNIQUE(payout_id, commission_line_id)",
        "A commission line can only appear once per payout.",
    )

    @api.constrains("amount", "payout_id", "commission_line_id")
    def _check_amount(self):
        for allocation in self:
            if allocation.payout_state == "cancelled":
                continue
            rounding = allocation.currency_id.rounding or 0.01
            if float_compare(allocation.amount, 0.0, precision_rounding=rounding) <= 0:
                raise ValidationError(_("Allocation amount must be greater than zero."))
            line = allocation.commission_line_id
            active_total = sum(
                other.amount
                for other in line.allocation_ids
                if other.payout_state != "cancelled"
            )
            if float_compare(active_total, line.commission_amount, precision_rounding=rounding) > 0:
                raise ValidationError(
                    _("Total payout allocations for a commission line cannot exceed its expected commission.")
                )

    @api.constrains("payout_id", "commission_line_id")
    def _check_consistency(self):
        for allocation in self:
            payout = allocation.payout_id
            line = allocation.commission_line_id
            if payout.state == "cancelled":
                continue
            if (
                line.agent_id != payout.agent_id
                or line.currency_id != payout.currency_id
                or line.company_id != payout.company_id
            ):
                raise ValidationError(
                    _("A payout can only contain commission lines for the same agent, company, and currency.")
                )

    @api.model_create_multi
    def create(self, vals_list):
        payout_ids = {vals["payout_id"] for vals in vals_list if vals.get("payout_id")}
        payouts = self.env["cc.textile.agent.commission.payout"].browse(payout_ids).exists()
        if any(payout.state != "draft" for payout in payouts):
            raise UserError(_("Commission allocations can only be added while the payout is in draft."))
        return super().create(vals_list)

    def write(self, vals):
        if {"amount", "payout_id", "commission_line_id"}.intersection(vals):
            if self.filtered(lambda allocation: allocation.payout_id.state != "draft"):
                raise UserError(_("Commission allocations can only be changed while the payout is in draft."))
            if vals.get("payout_id"):
                new_payout = self.env["cc.textile.agent.commission.payout"].browse(vals["payout_id"]).exists()
                if new_payout and new_payout.state != "draft":
                    raise UserError(_("Commission allocations can only be added to a draft payout."))
        return super().write(vals)

    def unlink(self):
        if self.env.context.get("cc_textile_force_allocation_unlink"):
            return super().unlink()
        if self.filtered(lambda allocation: allocation.payout_id.state != "draft"):
            raise UserError(_("Commission allocations can only be removed while the payout is in draft."))
        return super().unlink()


class CcTextileAgentCommissionPayout(models.Model):
    _name = "cc.textile.agent.commission.payout"
    _description = "Textile Agent Commission Payout"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "date desc, id desc"

    name = fields.Char(default="New", copy=False, readonly=True)
    agent_id = fields.Many2one("cc.textile.agent", required=True, ondelete="restrict", tracking=True)
    date = fields.Date(default=fields.Date.context_today, required=True, tracking=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency", required=True, default=lambda self: self.env.company.currency_id)
    allocation_ids = fields.One2many(
        "cc.textile.agent.commission.payout.line",
        "payout_id",
        string="Commission Allocations",
        copy=False,
    )
    payment_ids = fields.One2many("cc.textile.agent.commission.payout.payment", "payout_id", string="Payments", copy=False)
    total_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Total Commission",
    )
    paid_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Paid Amount",
    )
    balance_amount = fields.Monetary(
        compute="_compute_amounts",
        store=True,
        currency_field="currency_id",
        string="Balance",
    )
    note = fields.Text()
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("confirmed", "Confirmed"),
            ("partial", "Partially Paid"),
            ("paid", "Paid"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        tracking=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        payouts = super().create(vals_list)
        # Numbered after the insert so the number is drawn from the payout's own
        # company rather than whichever company the user happens to be working in.
        sequence = self.env["ir.sequence"].sudo()
        for payout in payouts:
            if payout.name in (False, "New", "/"):
                payout.name = (
                    sequence.with_company(payout.company_id).next_by_code(
                        "cc.textile.agent.commission.payout"
                    )
                    or "New"
                )
        for payout, vals in zip(payouts, vals_list):
            if payout.agent_id and "allocation_ids" not in vals:
                payout.action_load_available_lines()
        return payouts

    @api.depends("allocation_ids.amount", "payment_ids.amount", "payment_ids.state")
    def _compute_amounts(self):
        for payout in self:
            payout.total_amount = sum(payout.allocation_ids.mapped("amount"))
            payout.paid_amount = sum(payout.payment_ids.filtered(lambda payment: payment.state == "active").mapped("amount"))
            payout.balance_amount = max(payout.total_amount - payout.paid_amount, 0.0)

    @api.onchange("agent_id")
    def _onchange_agent_id(self):
        for payout in self:
            if payout.state != "draft" or not payout.agent_id:
                continue
            payout.company_id = payout.company_id or self.env.company
            payout.currency_id = payout.currency_id or self.env.company.currency_id
            commands = [Command.clear()]
            for line in payout._available_commission_lines():
                commands.append(Command.create({
                    "commission_line_id": line.id,
                    "amount": line.amount_payable_remaining,
                }))
            payout.allocation_ids = commands

    @api.constrains("agent_id", "currency_id", "company_id")
    def _check_lines(self):
        for payout in self:
            if payout.state == "cancelled":
                continue
            invalid_lines = payout.allocation_ids.commission_line_id.filtered(
                lambda line: line.agent_id != payout.agent_id
                or line.currency_id != payout.currency_id
                or line.company_id != payout.company_id
            )
            if invalid_lines:
                raise ValidationError(_("A payout can only contain commission lines for the same agent, company, and currency."))

    def write(self, vals):
        protected = {"allocation_ids", "agent_id", "currency_id", "company_id"}
        if protected.intersection(vals):
            locked = self.filtered(lambda payout: payout.state != "draft")
            if locked:
                raise UserError(_("Commission payout lines can only be changed in draft."))
        result = super().write(vals)
        if "agent_id" in vals:
            for payout in self.filtered(lambda row: row.state == "draft"):
                payout.action_load_available_lines()
        return result

    def unlink(self):
        if self.filtered(lambda payout: payout.state != "draft"):
            raise UserError(_("Only draft commission payouts can be deleted."))
        self.allocation_ids.unlink()
        return super().unlink()

    def _available_commission_lines(self):
        self.ensure_one()
        if not self.agent_id:
            return self.env["cc.textile.agent.commission.line"]
        return self.env["cc.textile.agent.commission.line"].search([
            ("agent_id", "=", self.agent_id.id),
            ("company_id", "=", self.company_id.id),
            ("currency_id", "=", self.currency_id.id),
            ("amount_payable_remaining", ">", 0),
        ])

    def action_load_available_lines(self):
        allocation_model = self.env["cc.textile.agent.commission.payout.line"]
        for payout in self:
            if payout.state != "draft":
                raise UserError(_("Available lines can only be loaded while the payout is in draft."))
            payout.allocation_ids.filtered(
                lambda allocation: allocation.commission_line_id.agent_id != payout.agent_id
                or allocation.commission_line_id.currency_id != payout.currency_id
                or allocation.commission_line_id.company_id != payout.company_id
            ).unlink()
            allocations_by_line = {allocation.commission_line_id: allocation for allocation in payout.allocation_ids}
            lines = payout._available_commission_lines() | payout.allocation_ids.commission_line_id
            for line in lines:
                existing = allocations_by_line.get(line)
                other_allocated = line.amount_allocated - (existing.amount if existing else 0.0)
                amount = line.currency_id.round(line.commission_payable - other_allocated)
                if float_compare(amount, 0.0, precision_rounding=line.currency_id.rounding) <= 0:
                    if existing:
                        existing.unlink()
                    continue
                if existing:
                    if line.currency_id.compare_amounts(existing.amount, amount):
                        existing.amount = amount
                else:
                    allocation_model.create({
                        "payout_id": payout.id,
                        "commission_line_id": line.id,
                        "amount": amount,
                    })
        return True

    def _check_allocations_within_payable(self):
        for payout in self:
            for allocation in payout.allocation_ids:
                line = allocation.commission_line_id
                other_allocated = sum(
                    other.amount
                    for other in line.allocation_ids
                    if other != allocation and other.payout_state != "cancelled"
                )
                available = line.commission_payable - other_allocated
                if float_compare(allocation.amount, available, precision_rounding=line.currency_id.rounding) > 0:
                    raise UserError(_(
                        "The allocation for invoice %(invoice)s (%(product)s) exceeds the commission payable "
                        "from customer payments. Lower the allocation or wait for more payments.",
                        invoice=line.account_move_id.display_name or line.display_name,
                        product=line.product_id.display_name or "-",
                    ))

    def action_confirm(self):
        for payout in self:
            if payout.state != "draft":
                continue
            if not payout.allocation_ids:
                raise UserError(_("Add commission lines before confirming the payout."))
            payout._check_allocations_within_payable()
            payout.state = "confirmed"
            payout.message_post(body=_("Commission payout confirmed. Included commission allocations are locked to this payout."))
        return True

    def action_register_payment(self):
        self.ensure_one()
        if self.state not in ("confirmed", "partial"):
            raise UserError(_("Payments can only be registered on confirmed or partially paid payouts."))
        if float_is_zero(self.balance_amount, precision_rounding=self.currency_id.rounding):
            raise UserError(_("This commission payout is already fully paid."))
        return {
            "type": "ir.actions.act_window",
            "name": _("Register Commission Payment"),
            "res_model": "cc.textile.agent.commission.payment.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_payout_id": self.id,
                "default_amount": self.balance_amount,
            },
        }

    def _register_payment(self, values):
        self.ensure_one()
        if self.state not in ("confirmed", "partial"):
            raise UserError(_("Payments can only be registered on confirmed or partially paid payouts."))
        values["payout_id"] = self.id
        payment = self.env["cc.textile.agent.commission.payout.payment"].create(values)
        self._sync_payment_state()
        return payment

    def _sync_payment_state(self):
        for payout in self.filtered(lambda row: row.state != "cancelled"):
            if payout.currency_id.is_zero(payout.paid_amount):
                if payout.state in ("partial", "paid"):
                    payout.state = "confirmed"
            elif float_compare(payout.paid_amount, payout.total_amount, precision_rounding=payout.currency_id.rounding) >= 0:
                payout.state = "paid"
            else:
                payout.state = "partial"
        return True

    def action_cancel(self):
        for payout in self:
            if payout.state == "cancelled":
                continue
            if payout.payment_ids.filtered(lambda payment: payment.state == "active") and not self.env.user.has_group("sales_team.group_sale_manager"):
                raise UserError(_("Only Sales Managers can cancel a commission payout with registered payments."))
            payout.payment_ids.filtered(lambda payment: payment.state == "active").with_context(
                cc_textile_cancel_payout=True
            ).write({"state": "cancelled"})
            payout.state = "cancelled"
            payout.message_post(body=_("Commission payout cancelled. The allocated commission is available for another payout."))
        return True


class CcTextileAgentCommissionPayoutPayment(models.Model):
    _name = "cc.textile.agent.commission.payout.payment"
    _description = "Textile Agent Commission Payout Payment"
    _order = "date desc, id desc"

    payout_id = fields.Many2one("cc.textile.agent.commission.payout", required=True, ondelete="cascade", index=True)
    company_id = fields.Many2one(related="payout_id.company_id", store=True, readonly=True, index=True)
    agent_id = fields.Many2one(related="payout_id.agent_id", store=True, readonly=True)
    currency_id = fields.Many2one(related="payout_id.currency_id", readonly=True)
    date = fields.Date(default=fields.Date.context_today, required=True)
    method = fields.Selection(
        [
            ("cash", "Cash"),
            ("upi", "UPI"),
            ("bank", "Bank"),
            ("other", "Other"),
        ],
        default="cash",
        required=True,
    )
    amount = fields.Monetary(required=True, currency_field="currency_id")
    reference = fields.Char()
    note = fields.Text()
    state = fields.Selection(
        [
            ("active", "Active"),
            ("cancelled", "Cancelled"),
        ],
        default="active",
        required=True,
    )

    @api.constrains("amount", "state")
    def _check_amount(self):
        for payment in self:
            if payment.state == "cancelled":
                continue
            if float_compare(payment.amount, 0.0, precision_rounding=payment.currency_id.rounding) <= 0:
                raise ValidationError(_("Payment amount must be greater than zero."))
            other_paid = sum((payment.payout_id.payment_ids - payment).filtered(lambda row: row.state == "active").mapped("amount"))
            if float_compare(other_paid + payment.amount, payment.payout_id.total_amount, precision_rounding=payment.currency_id.rounding) > 0:
                raise ValidationError(_("Payment amount cannot exceed the payout balance."))

    @api.model_create_multi
    def create(self, vals_list):
        payments = super().create(vals_list)
        payments.payout_id._sync_payment_state()
        return payments

    def write(self, vals):
        if (
            not self.env.context.get("cc_textile_cancel_payout")
            and self.filtered(lambda payment: payment.payout_id.state == "paid")
            and {"amount", "date", "method", "reference", "state"}.intersection(vals)
        ):
            raise UserError(_("Payments on a paid commission payout cannot be changed."))
        result = super().write(vals)
        if {"amount", "state"}.intersection(vals):
            self.payout_id._sync_payment_state()
        return result

    def unlink(self):
        raise UserError(_("Cancel commission payout payments instead of deleting them."))
