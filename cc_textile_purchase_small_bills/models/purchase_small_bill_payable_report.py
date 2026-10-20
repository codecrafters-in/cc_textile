from itertools import chain

from dateutil.relativedelta import relativedelta

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL


class CcTextilePurchaseSmallBillPayableReportHandler(models.AbstractModel):
    _name = "cc.textile.purchase.small.bill.payable.report.handler"
    _inherit = ["account.report.custom.handler"]
    _description = "Purchase Small Bill Payable Report Custom Handler"

    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options=previous_options)
        options["show_account"] = False
        options["aging_based_on"] = previous_options.get("aging_based_on") or "base_on_maturity_date"
        options["aging_interval"] = previous_options.get("aging_interval") or 30
        options["order_column"] = previous_options.get("order_column") or {
            "expression_label": "due_date",
            "direction": "ASC",
        }

        interval = options["aging_interval"]
        for column in options["columns"]:
            if column["expression_label"].startswith("period"):
                period_number = int(column["expression_label"].replace("period", "")) - 1
                if 0 <= period_number < 4:
                    column["name"] = f"{interval * period_number + 1}-{interval * (period_number + 1)}"

    def _report_custom_engine_purchase_small_bill_payable(self, expressions, options, date_scope, current_groupby, next_groupby, offset=0, limit=None, warnings=None):
        return self._purchase_small_bill_payable_engine_common(options, current_groupby, next_groupby, offset=offset, limit=limit)

    def _purchase_small_bill_payable_engine_common(self, options, current_groupby, next_groupby, offset=0, limit=None):
        if current_groupby not in (None, "partner_id", "move_id"):
            raise UserError(_("CH Payable only supports grouping by vendor and bill."))

        report = self.env["account.report"].browse(options["report_id"])
        report._check_groupby_fields((next_groupby.split(",") if next_groupby else []) + ([current_groupby] if current_groupby else []))

        rows = self._get_purchase_small_bill_payable_rows(report, options, current_groupby, offset=offset, limit=limit)
        if not current_groupby:
            return self._build_result_dict(rows)
        return [(row["grouping_key"], self._build_result_dict([row], current_groupby=current_groupby)) for row in rows]

    def _custom_unfold_all_batch_data_generator(self, report, options, lines_to_expand_by_function):
        batch_data = super()._custom_unfold_all_batch_data_generator(
            report, options, lines_to_expand_by_function
        ) or {}

        for expand_function_name, lines_to_expand in lines_to_expand_by_function.items():
            if expand_function_name != "_report_expand_unfoldable_line_with_groupby":
                continue
            for line_to_expand in lines_to_expand:
                report_line_id = report._get_res_id_from_line_id(line_to_expand["id"], "account.report.line")
                expressions = report.line_ids.expression_ids.filtered(
                    lambda expression: expression.report_line_id.id == report_line_id and expression.engine == "custom"
                )
                if not expressions:
                    continue

                for column_group_key, column_group_options in report._split_options_per_column_group(options).items():
                    move_rows_by_partner = {}
                    for row in self._get_purchase_small_bill_payable_rows(report, column_group_options, "move_id"):
                        move_rows_by_partner.setdefault(row["partner_id"], []).append(row)

                    partner_expression_totals = batch_data.setdefault(f"[{report_line_id}]=>partner_id", {}).setdefault(
                        column_group_key,
                        {expression: {"value": [], "sublines_info": set()} for expression in expressions},
                    )
                    for partner_id, move_rows in move_rows_by_partner.items():
                        partner_values = self._build_result_dict(move_rows, current_groupby="partner_id")
                        move_expression_totals = batch_data.setdefault(
                            f"[{report_line_id}]partner_id:{partner_id}=>move_id",
                            {},
                        ).setdefault(
                            column_group_key,
                            {expression: {"value": [], "sublines_info": set()} for expression in expressions},
                        )

                        for row in move_rows:
                            move_values = self._build_result_dict([row], current_groupby="move_id")
                            for expression in expressions:
                                move_expression_totals[expression]["value"].append(
                                    (row["grouping_key"], move_values[expression.subformula])
                                )

                        for expression in expressions:
                            partner_expression_totals[expression]["value"].append(
                                (partner_id, partner_values[expression.subformula])
                            )
                            partner_expression_totals[expression]["sublines_info"].add(partner_id)

        return batch_data

    def _get_purchase_small_bill_payable_rows(self, report, options, current_groupby, offset=0, limit=None):
        self.env["account.move"].flush_model([
            "state", "date", "invoice_date", "invoice_date_due", "move_type", "company_id",
            "amount_untaxed_signed", "amount_tax_signed",
        ])
        # The WT side is read straight from account_move_line / the partials, so both
        # have to be on disk before the raw query runs.
        self.env["account.move.line"].flush_model()
        self.env["account.partial.reconcile"].flush_model()
        self.env["cc.textile.purchase.small.invoice"].flush_model([
            "account_move_id",
            "partner_id",
            "currency_id",
            "company_id",
            "state",
            "total_amount",
            "invoice_date",
        ])
        self.env["cc.textile.purchase.small.invoice.payment"].flush_model([
            "small_invoice_id", "amount", "settled_amount", "date", "state",
        ])

        date_to = fields.Date.from_string(options["date"]["date_to"])
        interval = options["aging_interval"]
        periods = [(False, fields.Date.to_string(date_to))]
        period_count = len([column for column in options["columns"] if column["expression_label"].startswith("period")])
        for index in range(period_count - 1):
            start_date = fields.Date.to_string(date_to - relativedelta(days=(interval * index) + 1))
            end_date = fields.Date.to_string(date_to - relativedelta(days=interval * (index + 1))) if index < period_count - 2 else False
            periods.append((start_date, end_date))

        period_table = SQL(
            "(VALUES %s)" % ",".join("(%s, %s, %s)" for period in periods),
            *list(chain.from_iterable((period[0] or None, period[1] or None, i) for i, period in enumerate(periods))),
        )

        query = report._get_report_query(options, "strict_range", domain=[("account_id.account_type", "=", "liability_payable")])
        aging_date_field = SQL.identifier("invoice_date") if options["aging_based_on"] == "base_on_invoice_date" else SQL.identifier("date_maturity")
        # Payable lines carry a credit (negative) balance and vendor bills carry
        # negative signed amounts — flip both so the report shows positive dues.
        original_balance = report._currency_table_apply_rate(SQL(
            "-(account_move_line.balance - COALESCE(part_debit.amount, 0) + COALESCE(part_credit.amount, 0))"
        ))
        select_original_periods = SQL(",").join(
            SQL(
                """
                CASE WHEN period_table.period_index = %(period_index)s
                THEN SUM(%(balance_select)s)
                ELSE 0 END AS %(column_name)s
                """,
                period_index=index,
                balance_select=original_balance,
                column_name=SQL.identifier(f"period{index}"),
            )
            for index in range(period_count)
        )
        select_original_period_sums = SQL(",").join(
            SQL("SUM(%(period)s) AS %(period)s", period=SQL.identifier(f"period{index}"))
            for index in range(period_count)
        )

        small_conditions = self._get_small_invoice_conditions(report, options)
        # Standalone cash bills have no account_move — fall back to their own date.
        small_report_date = SQL(
            "COALESCE(account_move.invoice_date, small_invoice.invoice_date)"
        ) if options["aging_based_on"] == "base_on_invoice_date" else SQL(
            "COALESCE(account_move.invoice_date_due, account_move.invoice_date, account_move.date, small_invoice.invoice_date)"
        )
        select_small_periods = SQL(",").join(
            SQL(
                """
                CASE WHEN period_table.period_index = %(period_index)s
                THEN SUM(%(balance_select)s)
                ELSE 0 END AS %(column_name)s
                """,
                period_index=index,
                balance_select=SQL("small_invoice_remaining.remaining_amount"),
                column_name=SQL.identifier(f"period{index}"),
            )
            for index in range(period_count)
        )
        select_combined_periods = SQL(",").join(
            SQL("SUM(%(period)s) AS %(period)s", period=SQL.identifier(f"period{index}"))
            for index in range(period_count)
        )

        if current_groupby == "partner_id":
            select_grouping_key = SQL("partner_id AS grouping_key,")
            groupby_clause = SQL("GROUP BY partner_id")
            order_clause = SQL("ORDER BY partner_id")
        elif current_groupby:
            # One row per entry *and vendor*: standalone cash bills (no entry) and
            # opening-balance entries hold many vendors, each belonging under its own vendor.
            select_grouping_key = SQL("move_id AS grouping_key, partner_id,")
            groupby_clause = SQL("GROUP BY move_id, partner_id")
            order_clause = SQL("ORDER BY move_id, partner_id")
        else:
            select_grouping_key = SQL()
            groupby_clause = SQL()
            order_clause = SQL()

        tail_query = report._get_engine_query_tail(offset, limit)
        final_query = SQL(
            """
            WITH period_table(date_start, date_stop, period_index) AS (%(period_table)s),
            original_raw AS (
                SELECT
                    account_move_line.move_id,
                    account_move_line.partner_id,
                    ARRAY_AGG(DISTINCT account_move_line.invoice_date) FILTER (WHERE account_move_line.invoice_date IS NOT NULL) AS invoice_dates,
                    ARRAY_AGG(DISTINCT COALESCE(account_move_line.%(aging_date_field)s, account_move_line.date)) AS due_dates,
                    ARRAY_AGG(DISTINCT account_move_line.currency_id) FILTER (WHERE account_move_line.currency_id IS NOT NULL) AS currency_ids,
                    SUM(%(original_balance)s) AS original_due,
                    MAX(%(untaxed_select)s) AS untaxed_amount,
                    MAX(%(tax_select)s) AS tax_amount,
                    %(select_original_periods)s
                FROM %(table_references)s
                %(currency_table_join)s
                JOIN account_move am_amount ON am_amount.id = account_move_line.move_id
                LEFT JOIN LATERAL (
                    SELECT SUM(part.amount) AS amount, part.debit_move_id
                    FROM account_partial_reconcile part
                    WHERE part.max_date <= %(date_to)s AND part.debit_move_id = account_move_line.id
                    GROUP BY part.debit_move_id
                ) part_debit ON TRUE
                LEFT JOIN LATERAL (
                    SELECT SUM(part.amount) AS amount, part.credit_move_id
                    FROM account_partial_reconcile part
                    WHERE part.max_date <= %(date_to)s AND part.credit_move_id = account_move_line.id
                    GROUP BY part.credit_move_id
                ) part_credit ON TRUE
                JOIN period_table ON
                    (period_table.date_start IS NULL OR COALESCE(account_move_line.%(aging_date_field)s, account_move_line.date) <= DATE(period_table.date_start))
                    AND (period_table.date_stop IS NULL OR COALESCE(account_move_line.%(aging_date_field)s, account_move_line.date) >= DATE(period_table.date_stop))
                WHERE %(search_condition)s
                GROUP BY account_move_line.move_id, account_move_line.partner_id, period_table.period_index
                HAVING ROUND(SUM(%(original_balance)s), %(currency_precision)s) != 0
            ),
            original_by_move AS (
                SELECT
                    move_id,
                    partner_id,
                    invoice_dates[1] AS invoice_date,
                    due_dates[1] AS due_date,
                    currency_ids[1] AS currency_id,
                    SUM(original_due) AS original_due,
                    0.0 AS small_bill_due,
                    MAX(untaxed_amount) AS untaxed_amount,
                    MAX(tax_amount) AS tax_amount,
                    %(select_original_period_sums)s
                FROM original_raw
                GROUP BY move_id, partner_id, invoice_dates, due_dates, currency_ids
            ),
            small_invoice_remaining AS (
                SELECT
                    small_invoice.id,
                    small_invoice.account_move_id AS move_id,
                    small_invoice.partner_id,
                    small_invoice.currency_id,
                    COALESCE(account_move.invoice_date, small_invoice.invoice_date) AS invoice_date,
                    COALESCE(account_move.invoice_date_due, account_move.invoice_date, account_move.date, small_invoice.invoice_date) AS due_date,
                    %(small_report_date)s AS report_date,
                    %(small_remaining)s AS remaining_amount
                FROM cc_textile_purchase_small_invoice small_invoice
                LEFT JOIN account_move ON account_move.id = small_invoice.account_move_id
                %(small_currency_table_join)s
                LEFT JOIN (
                    SELECT small_invoice_id, SUM(settled_amount) AS paid_amount
                    FROM cc_textile_purchase_small_invoice_payment
                    WHERE state = 'active' AND date <= %(date_to)s
                    GROUP BY small_invoice_id
                ) payment ON payment.small_invoice_id = small_invoice.id
                WHERE small_invoice.state IN ('confirmed', 'done')
                    AND (
                        (small_invoice.account_move_id IS NOT NULL
                         AND account_move.move_type IN ('in_invoice', 'in_refund')
                         AND account_move.date <= %(date_to)s)
                        OR
                        (small_invoice.account_move_id IS NULL
                         AND COALESCE(small_invoice.invoice_date, %(date_to)s) <= %(date_to)s)
                    )
                    %(small_conditions)s
            ),
            small_raw AS (
                SELECT
                    move_id,
                    partner_id,
                    ARRAY_AGG(DISTINCT invoice_date) FILTER (WHERE invoice_date IS NOT NULL) AS invoice_dates,
                    ARRAY_AGG(DISTINCT due_date) FILTER (WHERE due_date IS NOT NULL) AS due_dates,
                    ARRAY_AGG(DISTINCT currency_id) FILTER (WHERE currency_id IS NOT NULL) AS currency_ids,
                    0.0 AS original_due,
                    SUM(%(small_balance)s) AS small_bill_due,
                    %(select_small_periods)s
                FROM small_invoice_remaining
                JOIN period_table ON
                    (period_table.date_start IS NULL OR small_invoice_remaining.report_date <= DATE(period_table.date_start))
                    AND (period_table.date_stop IS NULL OR small_invoice_remaining.report_date >= DATE(period_table.date_stop))
                WHERE ROUND(small_invoice_remaining.remaining_amount, %(currency_precision)s) != 0
                GROUP BY move_id, partner_id, period_table.period_index
            ),
            small_by_move AS (
                SELECT
                    move_id,
                    partner_id,
                    invoice_dates[1] AS invoice_date,
                    due_dates[1] AS due_date,
                    currency_ids[1] AS currency_id,
                    SUM(original_due) AS original_due,
                    SUM(small_bill_due) AS small_bill_due,
                    0.0 AS untaxed_amount,
                    0.0 AS tax_amount,
                    %(select_original_period_sums)s
                FROM small_raw
                GROUP BY move_id, partner_id, invoice_dates, due_dates, currency_ids
            ),
            combined_by_move AS (
                SELECT * FROM original_by_move
                UNION ALL
                SELECT * FROM small_by_move
            ),
            combined AS (
                SELECT
                    move_id,
                    partner_id,
                    MIN(invoice_date) AS invoice_date,
                    MIN(due_date) AS due_date,
                    MIN(currency_id) AS currency_id,
                    SUM(original_due) AS original_due,
                    SUM(small_bill_due) AS small_bill_due,
                    SUM(untaxed_amount) AS untaxed_amount,
                    SUM(tax_amount) AS tax_amount,
                    SUM(original_due + small_bill_due) AS total_due,
                    %(select_combined_periods)s
                FROM combined_by_move
                GROUP BY move_id, partner_id
                HAVING ROUND(SUM(original_due + small_bill_due), %(currency_precision)s) != 0
            )
            SELECT
                %(select_grouping_key)s
                CASE WHEN %(current_groupby)s = 'move_id' THEN MIN(invoice_date) ELSE NULL END AS invoice_date,
                CASE WHEN %(current_groupby)s = 'move_id' THEN MIN(due_date) ELSE NULL END AS due_date,
                CASE WHEN %(current_groupby)s = 'move_id' THEN MIN(currency_id) ELSE NULL END AS currency_id,
                SUM(original_due) AS original_due,
                SUM(small_bill_due) AS small_bill_due,
                SUM(untaxed_amount) AS untaxed_amount,
                SUM(tax_amount) AS tax_amount,
                SUM(total_due) AS total_due,
                %(select_combined_periods)s
            FROM combined
            %(groupby_clause)s
            %(order_clause)s
            %(tail_query)s
            """,
            period_table=period_table,
            aging_date_field=aging_date_field,
            original_balance=original_balance,
            untaxed_select=report._currency_table_apply_rate(SQL("-am_amount.amount_untaxed_signed")),
            tax_select=report._currency_table_apply_rate(SQL("-am_amount.amount_tax_signed")),
            select_original_periods=select_original_periods,
            table_references=query.from_clause,
            currency_table_join=report._currency_table_aml_join(options),
            date_to=options["date"]["date_to"],
            search_condition=query.where_clause,
            currency_precision=self.env.company.currency_id.decimal_places,
            select_original_period_sums=select_original_period_sums,
            small_report_date=small_report_date,
            small_balance=SQL("small_invoice_remaining.remaining_amount"),
            select_small_periods=select_small_periods,
            small_currency_table_join=self._get_small_invoice_currency_table_join(report, options),
            small_conditions=small_conditions,
            small_remaining=report._currency_table_apply_rate(SQL(
                "GREATEST(small_invoice.total_amount - COALESCE(payment.paid_amount, 0.0), 0.0)"
            )),
            select_combined_periods=select_combined_periods,
            select_grouping_key=select_grouping_key,
            current_groupby=current_groupby or "",
            groupby_clause=groupby_clause,
            order_clause=order_clause,
            tail_query=tail_query,
        )
        self.env.cr.execute(final_query)
        return self.env.cr.dictfetchall()

    def _get_small_invoice_currency_table_join(self, report, options):
        # Joined on the purchase small bill's own company so standalone cash bills
        # (no account_move) keep their currency-table row.
        return SQL(
            """
            JOIN %(currency_table)s
                ON small_invoice.company_id = account_currency_table.company_id
                AND (account_currency_table.period_key = %(period_key)s OR account_currency_table.period_key IS NULL)
            """,
            currency_table=report._get_currency_table(options),
            period_key=options["date"]["currency_table_period_key"],
        )

    def _get_small_invoice_conditions(self, report, options):
        conditions = [
            SQL("AND small_invoice.company_id IN %(company_ids)s", company_ids=tuple(report.get_report_company_ids(options))),
        ]
        if not options.get("all_entries"):
            conditions.append(SQL("AND (small_invoice.account_move_id IS NULL OR account_move.state = 'posted')"))
        else:
            conditions.append(SQL("AND (small_invoice.account_move_id IS NULL OR account_move.state != 'cancel')"))

        partner_ids = self._get_small_invoice_partner_ids(options)
        if partner_ids is not None:
            if not partner_ids:
                conditions.append(SQL("AND FALSE"))
            else:
                conditions.append(SQL("AND small_invoice.partner_id IN %(partner_ids)s", partner_ids=tuple(partner_ids)))

        forced_move_ids = self._get_forced_domain_values(options, "move_id")
        if forced_move_ids:
            conditions.append(SQL("AND small_invoice.account_move_id IN %(move_ids)s", move_ids=tuple(forced_move_ids)))

        return SQL(" ").join(conditions)

    def _get_small_invoice_partner_ids(self, options):
        partner_ids = set(int(partner_id) for partner_id in options.get("partner_ids", []))
        category_ids = [int(category_id) for category_id in options.get("partner_categories", [])]
        if category_ids:
            category_partner_ids = set(self.env["res.partner"].search([("category_id", "in", category_ids)]).ids)
            partner_ids = partner_ids & category_partner_ids if partner_ids else category_partner_ids

        forced_partner_ids = set(self._get_forced_domain_values(options, "partner_id"))
        if forced_partner_ids:
            partner_ids = partner_ids & forced_partner_ids if partner_ids else forced_partner_ids

        return partner_ids if partner_ids or category_ids or forced_partner_ids else None

    def _get_forced_domain_values(self, options, field_name):
        values = []
        for domain_leaf in options.get("forced_domain", []):
            if (
                isinstance(domain_leaf, tuple)
                and len(domain_leaf) == 3
                and domain_leaf[0] == field_name
                and domain_leaf[1] in ("=", "in")
            ):
                value = domain_leaf[2]
                if isinstance(value, (list, tuple)):
                    values.extend(value)
                else:
                    values.append(value)
        return values

    def _build_result_dict(self, rows, current_groupby=None):
        result = {
            "invoice_date": None,
            "due_date": None,
            "currency_id": None,
            "untaxed_amount": 0,
            "tax_amount": 0,
            "original_due": 0,
            "small_bill_due": 0,
            "total_due": 0,
            "has_sublines": True,
        }
        for index in range(6):
            result[f"period{index}"] = 0

        for row in rows:
            result["untaxed_amount"] += row["untaxed_amount"] or 0
            result["tax_amount"] += row["tax_amount"] or 0
            result["original_due"] += row["original_due"] or 0
            result["small_bill_due"] += row["small_bill_due"] or 0
            result["total_due"] += row["total_due"] or 0
            for index in range(6):
                result[f"period{index}"] += row[f"period{index}"] or 0

        if current_groupby == "move_id" and rows:
            row = rows[0]
            result.update({
                "invoice_date": row["invoice_date"],
                "due_date": row["due_date"],
                "currency_id": row["currency_id"],
                "has_sublines": False,
            })
        return result
