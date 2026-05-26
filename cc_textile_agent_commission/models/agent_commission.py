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
    amount_to_pay = fields.Monetary(
        compute="_compute_commission_totals",
        currency_field="currency_id",
        string="To Pay",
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

    def _compute_commission_totals(self):
        for agent in self:
            available_lines = agent.commission_line_ids.filtered(lambda line: not line.payout_id)
            agent.amount_to_pay = sum(available_lines.mapped("commission_amount"))
            agent.amount_paid = sum(agent.payout_ids.payment_ids.filtered(lambda payment: payment.state == "active").mapped("amount"))
            agent.payout_count = len(agent.payout_ids)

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
        return self._cc_textile_commission_lines_action(_("Available Agent Commissions"), [("payout_id", "=", False)])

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
            ("small_invoice", "Small Invoice"),
        ],
        required=True,
        index=True,
    )
    account_move_id = fields.Many2one("account.move", string="Invoice", ondelete="set null", index=True)
    account_move_line_id = fields.Many2one("account.move.line", string="Invoice Line", ondelete="set null", index=True)
    small_invoice_id = fields.Many2one("cc.textile.small.invoice", string="Small Invoice", ondelete="set null", index=True)
    small_invoice_line_id = fields.Many2one(
        "cc.textile.small.invoice.line",
        string="Small Invoice Line",
        ondelete="set null",
        index=True,
    )
    source_date = fields.Date(index=True)
    base_amount = fields.Monetary(required=True, currency_field="currency_id")
    commission_percent = fields.Float(string="Commission (%)", required=True)
    commission_rule_id = fields.Many2one("cc.textile.agent.commission.rule", string="Applied Rule", readonly=True)
    commission_amount = fields.Monetary(
        compute="_compute_commission_amount",
        store=True,
        currency_field="currency_id",
        string="Commission",
    )
    payout_id = fields.Many2one("cc.textile.agent.commission.payout", string="Payout", ondelete="set null", index=True)
    payout_state = fields.Selection(related="payout_id.state", store=True, string="Payout Status", readonly=True)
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
    amount_available = fields.Monetary(
        compute="_compute_reporting_amounts",
        store=True,
        currency_field="currency_id",
        string="Available Commission",
    )
    amount_in_payout = fields.Monetary(
        compute="_compute_reporting_amounts",
        store=True,
        currency_field="currency_id",
        string="In Payout Commission",
    )

    _account_move_line_uniq = models.Constraint(
        "UNIQUE(source_type, account_move_line_id)",
        "A commission line already exists for this invoice line.",
    )
    _small_invoice_line_uniq = models.Constraint(
        "UNIQUE(small_invoice_line_id)",
        "A commission line already exists for this small invoice line.",
    )

    @api.depends("base_amount", "commission_percent")
    def _compute_commission_amount(self):
        for line in self:
            line.commission_amount = line.currency_id.round(line.base_amount * line.commission_percent / 100.0)

    @api.depends("commission_amount", "payout_id", "payout_id.state")
    def _compute_reporting_amounts(self):
        for line in self:
            is_paid = line.payout_id.state == "paid"
            is_cancelled = line.payout_id.state == "cancelled"
            line.amount_paid = line.commission_amount if is_paid else 0.0
            line.amount_pending = 0.0 if is_paid or is_cancelled else line.commission_amount
            line.amount_available = line.commission_amount if not line.payout_id else 0.0
            line.amount_in_payout = (
                line.commission_amount
                if line.payout_id and line.payout_id.state in ("draft", "confirmed", "partial")
                else 0.0
            )

    def write(self, vals):
        if "payout_id" in vals:
            locked = self.filtered(lambda line: line.payout_id and line.payout_id.state != "draft")
            if locked:
                raise UserError(_("Commission lines can only be moved while their payout is in draft."))
            new_payout = self.env["cc.textile.agent.commission.payout"].browse(vals.get("payout_id")).exists()
            if new_payout and new_payout.state != "draft":
                raise UserError(_("Commission lines can only be added to a draft payout."))
        return super().write(vals)

    def unlink(self):
        if self.filtered("payout_id"):
            raise UserError(_("Commission lines already linked to a payout cannot be deleted."))
        return super().unlink()

    @api.model
    def action_refresh_commission_lines(self):
        existing_invoice_moves = self.sudo().search([
            ("source_type", "=", "invoice"),
            ("payout_id", "=", False),
            ("account_move_id", "!=", False),
        ]).account_move_id
        invoice_moves = self.env["account.move"].search([
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", self._cc_textile_commission_invoice_payment_states()),
        ]) | existing_invoice_moves
        self._sync_from_account_moves(invoice_moves)

        existing_small_invoices = self.sudo().search([
            ("source_type", "=", "small_invoice"),
            ("payout_id", "=", False),
            ("small_invoice_id", "!=", False),
        ]).small_invoice_id
        small_invoices = self.env["cc.textile.small.invoice"].search([
            ("state", "in", ("confirmed", "done")),
            ("payment_state", "=", "paid"),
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
        for move in moves:
            existing = self.sudo().search([("account_move_id", "=", move.id)])
            invoice_existing = existing.filtered(lambda line: line.source_type == "invoice")
            if not self._cc_textile_commission_sources_ready(move):
                existing.filtered(lambda line: not line.payout_id).unlink()
                continue

            valid_source_ids = set()
            invoice_lines = move.invoice_line_ids.filtered(
                lambda line: line.display_type in (False, "product")
                and line.product_id
            )
            for invoice_line in invoice_lines:
                values = self._prepare_account_move_line_values(invoice_line)
                if not values:
                    continue
                valid_source_ids.add(invoice_line.id)
                line = invoice_existing.filtered(lambda row: row.account_move_line_id == invoice_line)[:1]
                if line and not line.payout_id:
                    line.write(values)
                elif not line:
                    self.sudo().create(values)

            stale_lines = invoice_existing.filtered(
                lambda line: not line.payout_id and line.account_move_line_id.id not in valid_source_ids
            )
            (stale_lines | existing.filtered(lambda line: not line.payout_id and line.source_type == "small_invoice")).unlink()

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
        if (
            move.move_type != "out_invoice"
            or move.state != "posted"
            or move.payment_state not in self._cc_textile_commission_invoice_payment_states()
        ):
            return False
        small_invoices = self._cc_textile_active_small_invoices(move)
        return not small_invoices or all(invoice.payment_state == "paid" for invoice in small_invoices)

    @api.model
    def _cc_textile_small_amount_for_invoice_line(self, invoice_line):
        small_invoices = self._cc_textile_active_small_invoices(invoice_line.move_id)
        small_lines = small_invoices.line_ids.filtered(lambda line: line.account_move_line_id == invoice_line)
        return sum(small_lines.mapped("small_bill_amount"))

    @api.model
    def _prepare_account_move_line_values(self, invoice_line):
        move = invoice_line.move_id
        partner = move.commercial_partner_id or move.partner_id
        agent = partner.cc_textile_agent_id
        if not agent:
            return False
        rate, rule = agent._cc_textile_rule_rate(partner, invoice_line.product_id)
        if float_is_zero(rate, precision_digits=2):
            return False
        base_amount = invoice_line.price_subtotal + self._cc_textile_small_amount_for_invoice_line(invoice_line)
        if float_is_zero(base_amount, precision_rounding=invoice_line.currency_id.rounding):
            return False
        sale_line = invoice_line.sale_line_ids[:1]
        return {
            "agent_id": agent.id,
            "partner_id": partner.id,
            "customer_type_id": partner.cc_textile_customer_type_id.id,
            "sale_order_id": sale_line.order_id.id if sale_line else False,
            "sale_order_line_id": sale_line.id,
            "product_id": invoice_line.product_id.id,
            "company_id": move.company_id.id,
            "currency_id": move.currency_id.id,
            "source_type": "invoice",
            "account_move_id": move.id,
            "account_move_line_id": invoice_line.id,
            "source_date": move.invoice_date or move.date,
            "base_amount": base_amount,
            "commission_percent": rate,
            "commission_rule_id": rule.id or False,
        }

    @api.model
    def _sync_from_small_invoices(self, invoices):
        self._sync_from_account_moves(invoices.account_move_id)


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
    line_ids = fields.One2many(
        "cc.textile.agent.commission.line",
        "payout_id",
        string="Commission Lines",
        domain="[('agent_id', '=', agent_id), ('currency_id', '=', currency_id)]",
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
        sequence = self.env["ir.sequence"].sudo()
        for vals in vals_list:
            if vals.get("name", "New") == "New":
                vals["name"] = sequence.next_by_code("cc.textile.agent.commission.payout") or "New"
        payouts = super().create(vals_list)
        for payout, vals in zip(payouts, vals_list):
            if payout.agent_id and "line_ids" not in vals:
                payout.action_load_available_lines()
        return payouts

    @api.depends("line_ids.commission_amount", "payment_ids.amount", "payment_ids.state")
    def _compute_amounts(self):
        for payout in self:
            payout.total_amount = sum(payout.line_ids.mapped("commission_amount"))
            payout.paid_amount = sum(payout.payment_ids.filtered(lambda payment: payment.state == "active").mapped("amount"))
            payout.balance_amount = max(payout.total_amount - payout.paid_amount, 0.0)

    @api.onchange("agent_id")
    def _onchange_agent_id(self):
        for payout in self:
            if payout.state != "draft" or not payout.agent_id:
                continue
            payout.company_id = payout.company_id or self.env.company
            payout.currency_id = payout.currency_id or self.env.company.currency_id
            payout.line_ids = [Command.set(payout._available_commission_lines().ids)]

    @api.constrains("line_ids", "agent_id", "currency_id", "company_id")
    def _check_lines(self):
        for payout in self:
            if payout.state == "cancelled":
                continue
            invalid_lines = payout.line_ids.filtered(
                lambda line: line.agent_id != payout.agent_id
                or line.currency_id != payout.currency_id
                or line.company_id != payout.company_id
            )
            if invalid_lines:
                raise ValidationError(_("A payout can only contain commission lines for the same agent, company, and currency."))

    def write(self, vals):
        protected = {"line_ids", "agent_id", "currency_id", "company_id"}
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
        self.line_ids.write({"payout_id": False})
        return super().unlink()

    def _available_commission_lines(self):
        self.ensure_one()
        if not self.agent_id:
            return self.env["cc.textile.agent.commission.line"]
        return self.env["cc.textile.agent.commission.line"].search([
            ("agent_id", "=", self.agent_id.id),
            ("company_id", "=", self.company_id.id),
            ("currency_id", "=", self.currency_id.id),
            ("payout_id", "=", False),
        ])

    def action_load_available_lines(self):
        for payout in self:
            if payout.state != "draft":
                raise UserError(_("Available lines can only be loaded while the payout is in draft."))
            available_lines = payout._available_commission_lines()
            payout.line_ids = [Command.set((payout.line_ids | available_lines).ids)]
        return True

    def action_confirm(self):
        for payout in self:
            if payout.state != "draft":
                continue
            if not payout.line_ids:
                raise UserError(_("Add commission lines before confirming the payout."))
            payout.state = "confirmed"
            payout.message_post(body=_("Commission payout confirmed. Included commission lines are locked to this payout."))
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
            payout.line_ids.write({"payout_id": False})
            payout.state = "cancelled"
            payout.message_post(body=_("Commission payout cancelled. Commission lines are available for another payout."))
        return True


class CcTextileAgentCommissionPayoutPayment(models.Model):
    _name = "cc.textile.agent.commission.payout.payment"
    _description = "Textile Agent Commission Payout Payment"
    _order = "date desc, id desc"

    payout_id = fields.Many2one("cc.textile.agent.commission.payout", required=True, ondelete="cascade", index=True)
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
