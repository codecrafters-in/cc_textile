import calendar
import re
from datetime import date as date_type

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# How the number is produced for a document type.
ENGINE_IR_SEQUENCE = "ir_sequence"  # ir.sequence + next_by_code
ENGINE_ACCOUNT_MOVE = "account_move"  # account.move sequence.mixin
ENGINE_PICKING_TYPE = "picking_type"  # ir.sequence owned by a stock.picking.type

CATEGORIES = [
    ("sale", "Sales"),
    ("purchase", "Purchase"),
    ("ch_sale", "CH Sales"),
    ("ch_purchase", "CH Purchase"),
    ("stock", "Stock"),
    ("other", "Other"),
]

# Tokens the user may put in a prefix.  They are rendered by this module for the
# account.move engine, and handed to ir.sequence untouched for the other two
# (ir.sequence understands the very same %(...)s names).
PREFIX_TOKEN_RE = re.compile(r"%\((\w+)\)s")
KNOWN_TOKENS = {"year", "y", "month", "range_year", "range_year_end"}

# Warehouse token, resolved per picking type at sync time.  Deliberately not a
# %(...)s token: ir.sequence would try to interpolate it and raise.
WAREHOUSE_TOKEN = "{wh}"


class CcDocSequence(models.Model):
    _name = "cc.doc.sequence"
    _description = "Company Document Numbering"
    _order = "company_id, category, doc_type"
    _rec_name = "doc_type"

    company_id = fields.Many2one(
        "res.company",
        string="Company",
        required=True,
        ondelete="cascade",
        default=lambda self: self.env.company,
        index=True,
    )
    doc_type = fields.Selection(
        selection="_selection_doc_type",
        string="Document",
        required=True,
    )
    category = fields.Selection(
        CATEGORIES,
        string="Group",
        compute="_compute_from_doc_type",
        store=True,
        index=True,
    )
    engine = fields.Selection(
        [
            (ENGINE_IR_SEQUENCE, "Sequence"),
            (ENGINE_ACCOUNT_MOVE, "Journal Entry"),
            (ENGINE_PICKING_TYPE, "Operation Type"),
        ],
        compute="_compute_from_doc_type",
        store=True,
    )
    prefix = fields.Char(
        required=True,
        help="Text placed in front of the counter, e.g. ACR/INV/ produces ACR/INV/0001.\n"
        "Optional tokens: %(year)s, %(y)s, %(month)s, %(range_year)s, %(range_year_end)s.\n"
        "For operation types, {wh} is replaced by the warehouse short code.",
    )
    padding = fields.Integer(
        string="Digits",
        required=True,
        default=4,
        help="Number of digits in the counter. 4 gives 0001.",
    )
    sequence_id = fields.Many2one(
        "ir.sequence",
        string="Technical Sequence",
        readonly=True,
        ondelete="set null",
        copy=False,
        help="The ir.sequence record maintained for this line. Empty for invoices "
        "and bills, which are numbered by the accounting engine instead.",
    )
    preview = fields.Char(compute="_compute_preview")
    active = fields.Boolean(
        default=True,
        help="Archive a line to give that document type its standard Odoo numbering back.",
    )

    _company_doc_uniq = models.Constraint(
        "unique(company_id, doc_type)",
        "This company already has a numbering line for that document.",
    )

    # ------------------------------------------------------------------
    # Document type registry
    # ------------------------------------------------------------------
    @api.model
    def _get_doc_types(self):
        """Return the supported document types.

        Extend this in another module to register a new document::

            def _get_doc_types(self):
                types = super()._get_doc_types()
                types['my_doc'] = {
                    'label': 'My Doc', 'category': 'other',
                    'engine': 'ir_sequence', 'seq_code': 'my.model', 'doc_code': 'MD',
                }
                return types
        """
        types = {
            "sale_order": {
                "label": "Sales Order",
                "category": "sale",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "sale.order",
                "seq_name": "Sales Orders",
                "doc_code": "SO",
            },
            "out_invoice": {
                "label": "Customer Invoice",
                "category": "sale",
                "engine": ENGINE_ACCOUNT_MOVE,
                "move_type": "out_invoice",
                "doc_code": "INV",
            },
            "out_refund": {
                "label": "Credit Note",
                "category": "sale",
                "engine": ENGINE_ACCOUNT_MOVE,
                "move_type": "out_refund",
                "doc_code": "CN",
            },
            "purchase_order": {
                "label": "Purchase Order",
                "category": "purchase",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "purchase.order",
                "seq_name": "Purchase Orders",
                "doc_code": "PO",
            },
            "in_invoice": {
                "label": "Vendor Bill",
                "category": "purchase",
                "engine": ENGINE_ACCOUNT_MOVE,
                "move_type": "in_invoice",
                "doc_code": "BILL",
            },
            "in_refund": {
                "label": "Vendor Refund",
                "category": "purchase",
                "engine": ENGINE_ACCOUNT_MOVE,
                "move_type": "in_refund",
                "doc_code": "DN",
            },
            # One line covers every operation type. Odoo already appends each
            # operation's own short code (OUT, IN, INT, QC ...) after the prefix, so
            # a single entry yields ACR/OUT/00001, ACR/IN/00001, ACR/QC/00001 and
            # cannot collide the way one line per operation code would.
            "stock_picking": {
                "label": "Stock Transfers",
                "category": "stock",
                "engine": ENGINE_PICKING_TYPE,
                "doc_code": None,
            },
        }

        # --- CH sales documents (cc_textile_small_bills) ---
        if "cc.textile.small.bill" in self.env:
            types["cash_order"] = {
                "label": "Cash (CH) Order",
                "category": "ch_sale",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.cash.order",
                "seq_name": "Cash (CH) Orders",
                "doc_code": "CHO",
            }
            types["small_bill"] = {
                "label": "Small Bill",
                "category": "ch_sale",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.small.bill",
                "seq_name": "Small Bills Register",
                "doc_code": "SB",
            }
            types["small_invoice"] = {
                "label": "Small Bill Invoice",
                "category": "ch_sale",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.small.invoice",
                "seq_name": "Small Bill Invoices",
                "doc_code": "SBI",
            }
            types["small_invoice_payment"] = {
                "label": "Small Bill Receipt",
                "category": "ch_sale",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.small.invoice.payment",
                "seq_name": "Small Bill Receipts",
                "doc_code": "RCP",
            }

        # --- CH purchase documents (cc_textile_purchase_small_bills) ---
        if "cc.textile.purchase.small.bill" in self.env:
            types["cash_purchase_order"] = {
                "label": "Cash (CH) Purchase Order",
                "category": "ch_purchase",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.cash.purchase.order",
                "seq_name": "Cash (CH) Purchase Orders",
                "doc_code": "CHP",
            }
            types["purchase_small_bill"] = {
                "label": "Purchase Small Bill",
                "category": "ch_purchase",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.purchase.small.bill",
                "seq_name": "Purchase Small Bills Register",
                "doc_code": "PSB",
            }
            types["purchase_small_invoice"] = {
                "label": "Purchase Small Bill Invoice",
                "category": "ch_purchase",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.purchase.small.invoice",
                "seq_name": "Purchase Small Bill Invoices",
                "doc_code": "PSBI",
            }
            types["purchase_small_invoice_payment"] = {
                "label": "Purchase Small Bill Payment",
                "category": "ch_purchase",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.purchase.small.invoice.payment",
                "seq_name": "Purchase Small Bill Payments",
                "doc_code": "PPAY",
            }

        # --- CH books documents (cc_textile_ch_accounting) ---
        if "cc.textile.ch.receipt" in self.env:
            types["ch_receipt_customer"] = {
                "label": "CH Customer Receipt",
                "category": "ch_sale",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.ch.receipt.customer",
                "seq_name": "CH Customer Receipts",
                "doc_code": "CHR",
            }
            types["ch_receipt_supplier"] = {
                "label": "CH Vendor Payment",
                "category": "ch_purchase",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.ch.receipt.supplier",
                "seq_name": "CH Vendor Payments",
                "doc_code": "CHVP",
            }
            types["ch_cash_entry"] = {
                "label": "CH Cash Entry",
                "category": "other",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.ch.cash.entry",
                "seq_name": "CH Cash Entries",
                "doc_code": "CHCE",
            }
            types["ch_opening"] = {
                "label": "CH Opening",
                "category": "other",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.ch.opening",
                "seq_name": "CH Openings",
                "doc_code": "CHOB",
            }

        # --- Other custom registers ---
        if "cc.textile.agent.commission.payout" in self.env:
            types["agent_payout"] = {
                "label": "Agent Commission Payout",
                "category": "other",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.agent.commission.payout",
                "seq_name": "Agent Commission Payouts",
                "doc_code": "ACP",
            }
        if "cc.textile.manual.inward" in self.env:
            types["manual_inward"] = {
                "label": "Manual Inward",
                "category": "other",
                "engine": ENGINE_IR_SEQUENCE,
                "seq_code": "cc.textile.manual.inward",
                "seq_name": "Manual Inward References",
                "doc_code": "INW",
            }
        return types

    @api.model
    def _selection_doc_type(self):
        return [(key, info["label"]) for key, info in self._get_doc_types().items()]

    def _doc_type_info(self):
        self.ensure_one()
        info = self._get_doc_types().get(self.doc_type)
        if not info:
            raise ValidationError(
                _("Unknown document type %s. Its module is probably not installed.", self.doc_type)
            )
        return info

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("doc_type")
    def _compute_from_doc_type(self):
        types = self._get_doc_types()
        for record in self:
            info = types.get(record.doc_type) or {}
            record.category = info.get("category", "other")
            record.engine = info.get("engine", ENGINE_IR_SEQUENCE)

    @api.depends("prefix", "padding", "company_id", "doc_type")
    def _compute_preview(self):
        for record in self:
            if not record.prefix:
                record.preview = False
                continue
            try:
                prefix = record._render_prefix(warehouse="WH")
            except ValidationError:
                record.preview = False
                continue
            if record.engine == ENGINE_PICKING_TYPE:
                # Odoo appends each operation type's own short code after the
                # prefix, so show that rather than pretending the counter follows
                # the prefix directly.
                prefix = "%sOUT/" % prefix
            record.preview = "%s%s" % (prefix, str(1).zfill(max(record.padding, 1)))

    # ------------------------------------------------------------------
    # Prefix rendering
    # ------------------------------------------------------------------
    def _prefix_values(self, date=None):
        """Values available to the %(...)s tokens of a prefix."""
        self.ensure_one()
        date = fields.Date.to_date(date) or fields.Date.context_today(self)
        company = self.company_id
        last_month = int(company.fiscalyear_last_month or 12)
        last_day = int(company.fiscalyear_last_day or 31)
        last_day = min(last_day, calendar.monthrange(date.year, last_month)[1])
        if date > date_type(date.year, last_month, last_day):
            range_start, range_end = date, date + relativedelta(years=1)
        else:
            range_start, range_end = date + relativedelta(years=-1), date
        return {
            "year": "%04d" % date.year,
            "y": date.strftime("%y"),
            "month": "%02d" % date.month,
            "range_year": range_start.strftime("%y"),
            "range_year_end": range_end.strftime("%y"),
        }

    def _render_prefix(self, date=None, warehouse=None):
        """Resolve every token of the prefix into a concrete string."""
        self.ensure_one()
        prefix = self.prefix or ""
        unknown = set(PREFIX_TOKEN_RE.findall(prefix)) - KNOWN_TOKENS
        if unknown:
            raise ValidationError(
                _(
                    "Unknown token %(token)s in prefix %(prefix)s. Allowed tokens are: %(allowed)s.",
                    token=", ".join("%%(%s)s" % name for name in sorted(unknown)),
                    prefix=prefix,
                    allowed=", ".join("%%(%s)s" % name for name in sorted(KNOWN_TOKENS)),
                )
            )
        try:
            rendered = prefix % self._prefix_values(date)
        except (KeyError, TypeError, ValueError) as error:
            raise ValidationError(
                _("Prefix %(prefix)s cannot be read: %(error)s", prefix=prefix, error=error)
            ) from error
        return rendered.replace(WAREHOUSE_TOKEN, warehouse or "")

    def _expected_reset(self):
        """Which reset periodicity this prefix is meant to produce."""
        self.ensure_one()
        prefix = self.prefix or ""
        if "%(range_year" in prefix:
            return "year_range"
        if "%(year)s" in prefix or "%(y)s" in prefix:
            return "month" if "%(month)s" in prefix else "year"
        return "never"

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------
    @api.constrains("prefix", "padding", "doc_type", "company_id")
    def _check_prefix(self):
        move_model = self.env["account.move"]
        for record in self:
            if record.padding < 1 or record.padding > 12:
                raise ValidationError(_("Digits must be between 1 and 12."))
            sample = record._render_prefix(warehouse="WH")
            if not sample:
                raise ValidationError(_("The prefix cannot be empty."))
            if sample[-1].isdigit():
                raise ValidationError(
                    _(
                        "Prefix %s must not end with a digit, otherwise it runs into the "
                        "counter and the number becomes ambiguous.",
                        sample,
                    )
                )
            full = "%s%s" % (sample, "0" * record.padding)
            if record._doc_type_info()["engine"] == ENGINE_ACCOUNT_MOVE:
                if len(full) > 16:
                    raise ValidationError(
                        _(
                            "%(sample)s is %(length)s characters long. Invoice and bill numbers "
                            "must stay within 16 characters (GST rule 46(b)). Shorten the "
                            "company code or the number of digits.",
                            sample=full,
                            length=len(full),
                        )
                    )
                # Odoo infers how a number resets by pattern-matching it.  Make sure
                # the prefix produces the periodicity the user actually asked for --
                # a code like "AC20" would otherwise be read as the year 20 and get
                # silently rewritten every January.
                deduced = move_model._deduce_sequence_number_reset(full)
                expected = record._expected_reset()
                if deduced != expected:
                    raise ValidationError(
                        _(
                            "Odoo reads %(sample)s as a number that resets '%(deduced)s', but this "
                            "prefix is meant to reset '%(expected)s'. Digits inside a prefix are "
                            "interpreted as a year or month -- remove them from the company code.",
                            sample=full,
                            deduced=deduced,
                            expected=expected,
                        )
                    )

    @api.constrains("prefix", "doc_type", "company_id", "active")
    def _check_prefix_unique(self):
        for record in self.filtered("active"):
            # Global uniqueness, not per company: two companies sharing a prefix on a
            # shared journal would collide on account_move_unique_name, and two
            # document types sharing one would interleave their counters.
            duplicate = self.sudo().search(
                [("id", "!=", record.id), ("prefix", "=", record.prefix)],
                limit=1,
            )
            if duplicate:
                raise ValidationError(
                    _(
                        "Prefix %(prefix)s is already used by %(company)s / %(doc)s. Every company "
                        "and document type needs its own prefix, otherwise two documents can end "
                        "up with the same number.",
                        prefix=record.prefix,
                        company=duplicate.company_id.display_name,
                        doc=duplicate._doc_type_info()["label"],
                    )
                )

    # ------------------------------------------------------------------
    # CRUD -- keep the underlying sequences in step
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._sync_target()
        return records

    def write(self, vals):
        result = super().write(vals)
        if {"prefix", "padding", "active", "doc_type", "company_id"} & set(vals):
            self._sync_target()
        return result

    def unlink(self):
        sequences = self.sequence_id
        result = super().unlink()
        # Archive rather than delete: next_by_code skips archived records and falls
        # back to the global sequence, but the counter survives in case the line is
        # recreated later.
        sequences.sudo().write({"active": False})
        return result

    def _sync_target(self):
        for record in self:
            info = record._doc_type_info()
            if info["engine"] == ENGINE_IR_SEQUENCE:
                record._sync_ir_sequence(info)
            elif info["engine"] == ENGINE_PICKING_TYPE:
                record._sync_picking_types(info)
            # ENGINE_ACCOUNT_MOVE needs no sync: account.move reads this record
            # directly while it allocates a number.

    def _sync_ir_sequence(self, info):
        self.ensure_one()
        sequence_model = self.env["ir.sequence"].sudo()
        vals = {
            "name": "%s (%s)" % (info["seq_name"], self.company_id.name),
            "code": info["seq_code"],
            "prefix": self.prefix,
            "padding": self.padding,
            "company_id": self.company_id.id,
            "implementation": "standard",
            "active": self.active,
        }
        sequence = self.sequence_id
        if not sequence:
            # Never touch the global record shipped by the module: pointing it at a
            # company would make next_by_code return False for every other company.
            sequence = sequence_model.with_context(active_test=False).search(
                [("code", "=", info["seq_code"]), ("company_id", "=", self.company_id.id)],
                limit=1,
            )
        if sequence:
            sequence.write(vals)
        else:
            sequence = sequence_model.create(vals)
        if self.sequence_id != sequence:
            self.sequence_id = sequence

    def _sync_picking_types(self, info):
        self.ensure_one()
        picking_types = (
            self.env["stock.picking.type"]
            .sudo()
            .with_context(active_test=False)
            .search([("company_id", "=", self.company_id.id)])
        )
        seen = {}
        for picking_type in picking_types:
            if not picking_type.sequence_id:
                continue
            # Keep the operation's own short code as the tail, exactly like Odoo's
            # own "WH/OUT/" convention -- that is what keeps several operation types
            # in one warehouse apart.
            prefix = "%s%s/" % (
                self._render_prefix(warehouse=picking_type.warehouse_id.code or ""),
                picking_type.sequence_code,
            )
            if prefix in seen:
                raise ValidationError(
                    _(
                        "Operation types %(first)s and %(second)s would both use prefix "
                        "%(prefix)s, which would produce duplicate references. Add {wh} to the "
                        "prefix so each warehouse gets its own series.",
                        first=seen[prefix],
                        second=picking_type.display_name,
                        prefix=prefix,
                    )
                )
            seen[prefix] = picking_type.display_name
            sequence_vals = {"padding": self.padding, "active": True}
            if picking_type.sequence_id.prefix != prefix:
                # A new prefix starts a new series, so restart the counter.
                sequence_vals.update(prefix=prefix, number_next=1)
            picking_type.sequence_id.sudo().write(sequence_vals)

    # ------------------------------------------------------------------
    # Lookups used by the numbering engines
    # ------------------------------------------------------------------
    @api.model
    def _get_move_config(self, company, move_type):
        """Active configuration line for an account.move, or an empty recordset."""
        doc_type = None
        for key, info in self._get_doc_types().items():
            if info["engine"] == ENGINE_ACCOUNT_MOVE and info.get("move_type") == move_type:
                doc_type = key
                break
        if not doc_type or not company:
            return self.browse()
        return self.sudo().search(
            [("company_id", "=", company.id), ("doc_type", "=", doc_type)], limit=1
        )

    @api.model
    def _needs_warehouse_token(self, company):
        """True when the company keeps stock in more than one warehouse."""
        return (
            self.env["stock.warehouse"].sudo().search_count([("company_id", "=", company.id)]) > 1
        )

    @api.model
    def _generate_for_company(self, company, doc_types=None, overwrite=False):
        """Create the missing numbering lines for a company from its short code."""
        if not company.cc_doc_code:
            return self.browse()
        types = self._get_doc_types()
        keys = doc_types or list(types)
        existing = self.sudo().with_context(active_test=False).search(
            [("company_id", "=", company.id), ("doc_type", "in", keys)]
        )
        by_type = {line.doc_type: line for line in existing}
        lines = self.browse()
        for key in keys:
            info = types.get(key)
            if not info:
                continue
            doc_code = info.get("doc_code")
            if doc_code:
                prefix = "%s/%s/" % (company.cc_doc_code, doc_code)
            elif info["engine"] == ENGINE_PICKING_TYPE and self._needs_warehouse_token(company):
                # Several warehouses would otherwise produce the same reference in
                # each of them, so name the warehouse up front.
                prefix = "%s/%s/" % (company.cc_doc_code, WAREHOUSE_TOKEN)
            else:
                prefix = "%s/" % company.cc_doc_code
            line = by_type.get(key)
            if line:
                if overwrite:
                    line.write({"prefix": prefix, "active": True})
            else:
                line = self.sudo().create(
                    {"company_id": company.id, "doc_type": key, "prefix": prefix}
                )
            lines |= line
        # Every line for the requested documents, whether it was just created or was
        # already there -- callers use this to inspect or adjust the configuration.
        return lines
