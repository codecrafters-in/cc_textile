import io
import re

import xlsxwriter
from xlsxwriter.utility import xl_col_to_name

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import formatLang


class CcTextileAgentStatementWizard(models.TransientModel):
    _name = "cc.textile.agent.statement.wizard"
    _description = "Agent Outstanding Statement"

    agent_ids = fields.Many2many("cc.textile.agent", string="Agents", required=True)
    include_invoices = fields.Boolean(string="Invoices", default=True)
    include_small_bills = fields.Boolean(string="Order Form (Small Bills)")
    # Days past the due date set by the payment terms; 0 = no limit.
    overdue_from = fields.Integer(
        string="Overdue from (days)",
        help="Only list bills at least this many days past their due date (from the payment terms). "
             "0 also lists bills that are not due yet.",
    )
    overdue_to = fields.Integer(
        string="Overdue to (days)",
        help="Only list bills at most this many days past their due date. 0 = no upper limit.",
    )
    # Opt-in: nothing goes out unless the user ticks a channel and presses Send.
    send_whatsapp = fields.Boolean(string="Send on WhatsApp")
    send_email = fields.Boolean(string="Send by Email")
    missing_phone_agent_ids = fields.Many2many(
        "cc.textile.agent",
        compute="_compute_missing_contact",
        string="Agents without WhatsApp number",
    )
    missing_email_agent_ids = fields.Many2many(
        "cc.textile.agent",
        compute="_compute_missing_contact",
        string="Agents without email",
    )

    @api.model
    def default_get(self, fields_list):
        self.env["cc.textile.agent"]._cc_textile_ensure_statement_access()
        values = super().default_get(fields_list)
        # Opened from the agents list "Action" menu: preselect the selected agents.
        if "agent_ids" in fields_list and not values.get("agent_ids") \
                and self.env.context.get("active_model") == "cc.textile.agent":
            values["agent_ids"] = [(6, 0, self.env.context.get("active_ids") or [])]
        return values

    @api.constrains("overdue_from", "overdue_to")
    def _check_overdue_days(self):
        for wizard in self:
            if wizard.overdue_from < 0 or wizard.overdue_to < 0:
                raise ValidationError(_("Overdue days cannot be negative."))
            if wizard.overdue_to and wizard.overdue_from > wizard.overdue_to:
                raise ValidationError(_("Overdue 'from' days must not be more than 'to' days."))

    @api.depends("agent_ids")
    def _compute_missing_contact(self):
        for wizard in self:
            wizard.missing_phone_agent_ids = wizard.agent_ids.filtered(
                lambda agent: not agent.partner_id._whatsapp_phone()
            )
            wizard.missing_email_agent_ids = wizard.agent_ids.filtered(lambda agent: not agent.partner_id.email)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _get_scope(self):
        self.ensure_one()
        can_ch = self.env["res.config.settings"]._cc_textile_small_bills_enabled()
        return {
            "include_invoices": self.include_invoices,
            "include_small_bills": self.include_small_bills and can_ch,
            "min_days": self.overdue_from,
            "max_days": self.overdue_to,
        }

    def _agents_with_pending(self):
        """``[(agent, statement_data)]`` for the agents that have something pending."""
        self.ensure_one()
        self.agent_ids._cc_textile_ensure_statement_access()
        scope = self._get_scope()
        if not scope["include_invoices"] and not scope["include_small_bills"]:
            raise UserError(_("Select Invoices and/or Order Form."))
        result = []
        for agent in self.agent_ids:
            data = agent._cc_textile_statement_data(
                scope["include_invoices"], scope["include_small_bills"], scope["min_days"], scope["max_days"]
            )
            if data["customers"]:
                result.append((agent, data))
        if not result:
            if scope["min_days"] or scope["max_days"]:
                raise UserError(_(
                    "The selected agent(s) have no pending bills matching \"%(filter)s\" in the selected section(s).",
                    filter=self.env["cc.textile.agent"]._cc_textile_overdue_label(scope["min_days"], scope["max_days"]),
                ))
            raise UserError(_("The selected agent(s) have no pending bills in the selected section(s)."))
        return result

    def _report_with_scope(self):
        scope = self._get_scope()
        return self.env.ref("cc_textile_agent_statement.action_report_agent_statement").with_context(
            cc_agent_stmt_include_invoices=scope["include_invoices"],
            cc_agent_stmt_include_small_bills=scope["include_small_bills"],
            cc_agent_stmt_min_days=scope["min_days"],
            cc_agent_stmt_max_days=scope["max_days"],
        )

    def _statement_attachment(self, agent):
        pdf, _dummy = self._report_with_scope()._render_qweb_pdf(
            "cc_textile_agent_statement.action_report_agent_statement", agent.ids
        )
        return self.env["ir.attachment"].create({
            "name": "Agent Statement - %s.pdf" % (agent.name or "Agent").replace("/", "_"),
            "type": "binary",
            "raw": pdf,
            "res_model": "cc.textile.agent",
            "res_id": agent.id,
            "mimetype": "application/pdf",
        })

    def _statement_xlsx(self, pending):
        """Excel workbook in three parts:

        * Summary: one row per customer with invoice and order form pending side by side;
        * one sheet per agent laid out like the PDF (customer > invoices / order forms,
          with subtotals) so it can be shared as is;
        * All Bills: every bill in one filterable list (sort by overdue days, type...).
        """
        _ = self.env._
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {"in_memory": True})
        fmt = {
            "title": book.add_format({"bold": True, "font_size": 14}),
            "label": book.add_format({"font_color": "#6b7280"}),
            "bold": book.add_format({"bold": True}),
            "note": book.add_format({"font_color": "#6b7280", "italic": True}),
            "head": book.add_format({"bold": True, "bg_color": "#f3f4f6", "bottom": 1, "text_wrap": True,
                                     "valign": "vcenter"}),
            "head_num": book.add_format({"bold": True, "bg_color": "#f3f4f6", "bottom": 1, "align": "right",
                                         "text_wrap": True, "valign": "vcenter"}),
            "customer": book.add_format({"bold": True, "font_size": 12, "bg_color": "#e5e7eb", "left": 5,
                                         "left_color": "#374151"}),
            "customer_fill": book.add_format({"bg_color": "#e5e7eb", "font_color": "#4b5563"}),
            "section": book.add_format({"bold": True, "font_color": "#374151", "font_size": 10}),
            "date": book.add_format({"num_format": "dd-mm-yyyy", "align": "left"}),
            "int": book.add_format({}),
            "money": book.add_format({"num_format": "#,##0.00"}),
            "pending": book.add_format({"num_format": "#,##0.00", "bold": True, "font_color": "#b42318"}),
            "overdue": book.add_format({"bold": True, "font_color": "#b42318", "align": "right"}),
            "not_due": book.add_format({"font_color": "#15803d", "align": "right"}),
            "sub_label": book.add_format({"bold": True, "bg_color": "#f9fafb", "top": 1, "top_color": "#d1d5db"}),
            "sub_int": book.add_format({"bold": True, "bg_color": "#f9fafb", "top": 1, "top_color": "#d1d5db"}),
            "sub_money": book.add_format({"bold": True, "bg_color": "#f9fafb", "top": 1, "top_color": "#d1d5db",
                                          "num_format": "#,##0.00"}),
            "sub_pending": book.add_format({"bold": True, "bg_color": "#f9fafb", "top": 1, "top_color": "#d1d5db",
                                            "num_format": "#,##0.00", "font_color": "#b42318"}),
            "total_label": book.add_format({"bold": True, "top": 2}),
            "total_int": book.add_format({"bold": True, "top": 2}),
            "total_money": book.add_format({"bold": True, "top": 2, "num_format": "#,##0.00"}),
            "total_pending": book.add_format({"bold": True, "top": 2, "num_format": "#,##0.00",
                                              "font_color": "#b42318"}),
        }
        scope = self._get_scope()
        with_inv, with_ch = scope["include_invoices"], scope["include_small_bills"]
        today = fields.Date.context_today(self)
        inv_label, ch_label = _("Invoice"), _("Order Form (cash bill)")
        sections = " + ".join(filter(None, [with_inv and _("Invoices"), with_ch and _("Order Form (cash bills)")]))
        days_label = self.env["cc.textile.agent"]._cc_textile_overdue_label(scope["min_days"], scope["max_days"])

        def agent_name(agent):
            return agent.partner_id.name or agent.name or _("Agent")

        def to_dt(value):
            return fields.Datetime.to_datetime(value)

        def write_header(sheet, agent=None):
            sheet.write(0, 0, _("Agent Outstanding Statement"), fmt["title"])
            info = [(_("Agent"), agent_name(agent))] if agent else []
            info += [(_("Statement date"), None), (_("Pending bills"), sections)]
            if days_label:
                info.append((_("Filter"), days_label))
            for offset, (key, value) in enumerate(info, start=1):
                sheet.write(offset, 0, key, fmt["label"])
                if value is None:
                    sheet.write_datetime(offset, 1, to_dt(today), fmt["date"])
                else:
                    sheet.write(offset, 1, value, fmt["bold"] if key == _("Agent") else None)
            return len(info) + 2

        def write_days(sheet, row, col, bill):
            if bill["not_due"]:
                sheet.write(row, col, _("Not due"), fmt["not_due"])
            else:
                sheet.write_number(row, col, bill["days"], fmt["overdue"])

        def write_notes(sheet, row):
            notes = [
                _("Invoice = tax invoice (WT). Order Form = cash / small bill (CH)."),
                _("Received includes payments and any discount, aadat or hamali allowed on the bill."),
                _("Overdue days count from the due date (payment terms) to the statement date; "
                  "\"Not due\" = due date not reached yet."),
            ]
            for offset, note in enumerate(notes):
                sheet.write(row + offset, 0, note, fmt["note"])

        def write_sum_row(sheet, row, label, first, last, cols, styles, values):
            """A totals row: SUBTOTAL formulas (ignore hidden / nested subtotals) with cached values."""
            sheet.write(row, 0, label, styles["label"])
            for col in range(1, max(cols) + 1):
                if col not in cols:
                    sheet.write_blank(row, col, None, styles["label"])
            for col, kind in cols.items():
                letter = xl_col_to_name(col)
                sheet.write_formula(row, col, "=SUBTOTAL(9,%s%d:%s%d)" % (letter, first + 1, letter, last + 1),
                                    styles[kind], values.get(col, 0))

        total_styles = {"label": fmt["total_label"], "int": fmt["total_int"], "money": fmt["total_money"],
                        "pending": fmt["total_pending"]}
        sub_styles = {"label": fmt["sub_label"], "int": fmt["sub_int"], "money": fmt["sub_money"],
                      "pending": fmt["sub_pending"]}

        # ---------------------------------------------------------- Summary
        summary = book.add_worksheet(_("Summary"))
        row = write_header(summary)
        columns = [(_("Agent"), 24, None), (_("Customer"), 30, None), (_("City"), 14, None)]
        if with_inv:
            columns += [(_("Invoices"), 9, "int"), (_("Invoice Pending"), 15, "money")]
        if with_ch:
            columns += [(_("Order Forms (cash)"), 11, "int"), (_("Order Form Pending"), 15, "money")]
        columns += [(_("Total Pending"), 15, "pending"), (_("Most overdue (days)"), 12, None)]
        for col, (name, width, kind) in enumerate(columns):
            summary.write(row, col, name, fmt["head_num"] if kind or col == len(columns) - 1 else fmt["head"])
            summary.set_column(col, col, width)
        summary.set_row(row, 30)
        first = row + 1
        sums = {}
        for agent, data in pending:
            for customer in data["customers"]:
                bills = customer["invoices"] + customer["small_bills"]
                row += 1
                values = [agent_name(agent), customer["partner"].name, customer["partner"].city or ""]
                if with_inv:
                    values += [len(customer["invoices"]), customer["invoice_totals"]["pending"]]
                if with_ch:
                    values += [len(customer["small_bills"]), customer["small_bill_totals"]["pending"]]
                values.append(customer["totals"]["pending"])
                for col, value in enumerate(values):
                    kind = columns[col][2]
                    if kind:
                        summary.write_number(row, col, value, fmt[kind])
                        sums[col] = sums.get(col, 0) + value
                    else:
                        summary.write(row, col, value)
                worst = max(bills, key=lambda bill: (not bill["not_due"], bill["days"]))
                write_days(summary, row, len(columns) - 1, worst)
        summary.autofilter(first - 1, 0, row, len(columns) - 1)
        write_sum_row(summary, row + 1, _("Grand Total"), first, row,
                      {col: kind for col, (_n, _w, kind) in enumerate(columns) if kind}, total_styles, sums)
        summary.freeze_panes(first, 2)
        write_notes(summary, row + 3)

        # ------------------------------------------- One sheet per agent (like the PDF)
        bill_columns = [(_("Bill Date"), 12), (_("Bill No."), 20), (_("Reference"), 18), (_("Due Date"), 12),
                        (_("Last Payment"), 13), (_("Overdue (days)"), 10), (_("Total"), 15), (_("Received"), 15),
                        (_("Pending"), 15)]
        money_cols = {6: "money", 7: "money", 8: "pending"}
        used = {_("Summary").lower(), _("All Bills").lower()}
        for agent, data in pending:
            name = re.sub(r"[\[\]:*?/\\']", " ", agent_name(agent)).strip()[:28] or _("Agent")
            sheet_name, n = name, 2
            while sheet_name.lower() in used:
                sheet_name, n = "%s %d" % (name[:27], n), n + 1
            used.add(sheet_name.lower())
            sheet = book.add_worksheet(sheet_name)
            for col, (_n, width) in enumerate(bill_columns):
                sheet.set_column(col, col, width)
            row = write_header(sheet, agent)

            # Agent summary, like the PDF's top table.
            for col, name in enumerate([_("Summary"), _("Bills"), "", "", "", "", _("Total"), _("Received"),
                                        _("Pending")]):
                sheet.write(row, col, name, fmt["head_num"] if col in (1, 6, 7, 8) else fmt["head"])
            parts = []
            if with_inv:
                parts.append((_("Invoices"), data["invoice_count"], data["invoice_totals"]))
            if with_ch:
                parts.append((_("Order Form (cash bills)"), data["small_bill_count"], data["small_bill_totals"]))
            for label_text, count, totals in parts:
                row += 1
                sheet.write(row, 0, label_text)
                sheet.write_number(row, 1, count)
                sheet.write_number(row, 6, totals["total"], fmt["money"])
                sheet.write_number(row, 7, totals["received"], fmt["money"])
                sheet.write_number(row, 8, totals["pending"], fmt["pending"])
            row += 1
            sheet.write(row, 0, _("Grand Total"), fmt["total_label"])
            sheet.write_number(row, 1, data["invoice_count"] + data["small_bill_count"], fmt["total_int"])
            for col in (2, 3, 4, 5):
                sheet.write_blank(row, col, None, fmt["total_label"])
            for col, key in ((6, "total"), (7, "received"), (8, "pending")):
                sheet.write_number(row, col, data["grand_totals"][key], total_styles[money_cols[col]])
            row += 2

            for customer in data["customers"]:
                partner = customer["partner"]
                details = " · ".join(filter(None, [partner.city, partner.vat and "GSTIN %s" % partner.vat]))
                sheet.write(row, 0, partner.name, fmt["customer"])
                sheet.merge_range(row, 1, row, 8, details, fmt["customer_fill"])
                row += 1
                for kind, rows, totals in ((_("Invoices"), customer["invoices"], customer["invoice_totals"]),
                                           (_("Order Form (cash bills)"), customer["small_bills"],
                                            customer["small_bill_totals"])):
                    if not rows:
                        continue
                    sheet.write(row, 0, kind.upper(), fmt["section"])
                    row += 1
                    for col, (name, _w) in enumerate(bill_columns):
                        sheet.write(row, col, name, fmt["head_num"] if col >= 5 else fmt["head"])
                    first = row + 1
                    for bill in rows:
                        row += 1
                        for col, key in ((0, "date"), (3, "due_date"), (4, "payment_date")):
                            if bill[key]:
                                sheet.write_datetime(row, col, to_dt(bill[key]), fmt["date"])
                            elif key == "payment_date":
                                sheet.write(row, col, "—", fmt["label"])
                        sheet.write(row, 1, bill["number"])
                        sheet.write(row, 2, bill["ref"])
                        write_days(sheet, row, 5, bill)
                        sheet.write_number(row, 6, bill["total"], fmt["money"])
                        sheet.write_number(row, 7, bill["received"], fmt["money"])
                        sheet.write_number(row, 8, bill["pending"], fmt["pending"])
                    row += 1
                    write_sum_row(sheet, row, _("%s subtotal", kind), first, row - 1, money_cols, sub_styles,
                                  {6: totals["total"], 7: totals["received"], 8: totals["pending"]})
                    row += 1
                if customer["invoices"] and customer["small_bills"]:
                    sheet.write(row, 0, _("Customer total"), fmt["total_label"])
                    for col in range(1, 6):
                        sheet.write_blank(row, col, None, fmt["total_label"])
                    for col, key in ((6, "total"), (7, "received"), (8, "pending")):
                        sheet.write_number(row, col, customer["totals"][key], total_styles[money_cols[col]])
                    row += 1
                row += 1
            write_notes(sheet, row)
            sheet.fit_to_pages(1, 0)
            sheet.set_portrait()
            sheet.set_paper(9)  # A4

        # ---------------------------------------------------------- All Bills
        sheet = book.add_worksheet(_("All Bills"))
        row = write_header(sheet)
        columns = [(_("Agent"), 24), (_("Customer"), 30), (_("City"), 14), (_("GSTIN"), 17), (_("Type"), 20),
                   (_("Bill Date"), 12), (_("Bill No."), 18), (_("Reference"), 18), (_("Due Date"), 12),
                   (_("Last Payment"), 13), (_("Overdue (days)"), 10), (_("Total"), 15), (_("Received"), 15),
                   (_("Pending"), 15)]
        for col, (name, width) in enumerate(columns):
            sheet.write(row, col, name, fmt["head_num"] if col >= 10 else fmt["head"])
            sheet.set_column(col, col, width)
        first = row + 1
        sums = {11: 0.0, 12: 0.0, 13: 0.0}
        for agent, data in pending:
            for customer in data["customers"]:
                partner = customer["partner"]
                for kind, rows in ((inv_label, customer["invoices"]), (ch_label, customer["small_bills"])):
                    for bill in rows:
                        row += 1
                        sheet.write(row, 0, agent_name(agent))
                        sheet.write(row, 1, partner.name)
                        sheet.write(row, 2, partner.city or "")
                        sheet.write(row, 3, partner.vat or "")
                        sheet.write(row, 4, kind)
                        for col, key in ((5, "date"), (8, "due_date"), (9, "payment_date")):
                            if bill[key]:
                                sheet.write_datetime(row, col, to_dt(bill[key]), fmt["date"])
                        sheet.write(row, 6, bill["number"])
                        sheet.write(row, 7, bill["ref"])
                        write_days(sheet, row, 10, bill)
                        sheet.write_number(row, 11, bill["total"], fmt["money"])
                        sheet.write_number(row, 12, bill["received"], fmt["money"])
                        sheet.write_number(row, 13, bill["pending"], fmt["pending"])
                        for col, key in ((11, "total"), (12, "received"), (13, "pending")):
                            sums[col] += bill[key]
        sheet.autofilter(first - 1, 0, row, len(columns) - 1)
        write_sum_row(sheet, row + 1, _("Grand Total"), first, row, {11: "money", 12: "money", 13: "pending"},
                      total_styles, sums)
        sheet.freeze_panes(first, 2)
        write_notes(sheet, row + 3)

        book.close()
        return output.getvalue()

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def _log_statement(self, agent, data, attachment, channels=None):
        """Keep a copy of the statement in the agent's log (internal note)."""
        pending = formatLang(self.env, data["grand_totals"]["pending"], currency_obj=data["currency"])
        if channels:
            body = _("Outstanding statement sent by %(channels)s: pending %(pending)s.",
                     channels=", ".join(channels), pending=pending)
        else:
            body = _("Outstanding statement downloaded (not sent): pending %(pending)s.", pending=pending)
        agent.message_post(body=body, attachment_ids=attachment.ids, subtype_xmlid="mail.mt_note")

    def action_print(self):
        """Download only: nothing is sent; a copy is logged on each agent."""
        self.ensure_one()
        pending = self._agents_with_pending()
        for agent, data in pending:
            self._log_statement(agent, data, self._statement_attachment(agent))
        agents = self.env["cc.textile.agent"].browse([agent.id for agent, _data in pending])
        return self._report_with_scope().report_action(agents)

    def action_export_xlsx(self):
        """Download the statement as an Excel sheet (nothing is sent)."""
        self.ensure_one()
        pending = self._agents_with_pending()
        if len(pending) == 1:
            agent = pending[0][0]
            filename = "Agent Statement - %s.xlsx" % (agent.partner_id.name or agent.name or "Agent").replace("/", "_")
        else:
            filename = "Agent Statements - %s.xlsx" % fields.Date.context_today(self)
        attachment = self.env["ir.attachment"].create({
            "name": filename,
            "type": "binary",
            "raw": self._statement_xlsx(pending),
            "res_model": self._name,
            "res_id": self.id,
            "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        })
        for agent, data in pending:
            # Text only: the workbook may hold other agents' figures too.
            agent.message_post(
                body=_("Outstanding statement exported to Excel: pending %(pending)s.",
                       pending=formatLang(self.env, data["grand_totals"]["pending"], currency_obj=data["currency"])),
                subtype_xmlid="mail.mt_note",
            )
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s?download=true" % attachment.id,
            "target": "download",
        }

    def action_send(self):
        self.ensure_one()
        if not self.send_whatsapp and not self.send_email:
            raise UserError(_("Select WhatsApp and/or Email."))
        report = template = False
        if self.send_whatsapp:
            # Reuses the approved Interakt "Customer Statement" template; sent on the
            # agent's contact it reads "Hi <agent>, ... N open item(s), total outstanding X".
            report = self.env["cc.wp.reports"].sudo()._get_report("small_bill_statement")
            if not report:
                raise UserError(_("The WhatsApp statement template (small_bill_statement) is not configured."))
        if self.send_email:
            template = self.env.ref("cc_textile_agent_statement.mail_template_agent_statement")

        sent, skipped = [], []
        for agent, data in self._agents_with_pending():
            phone = agent.partner_id._whatsapp_phone() if self.send_whatsapp else False
            email = agent.partner_id.email if self.send_email else False
            if not phone and not email:
                skipped.append(agent.name)
                continue
            attachment = self._statement_attachment(agent)
            channels = []
            if phone:
                report.send(
                    agent.partner_id,
                    values={
                        "2": str(data["invoice_count"] + data["small_bill_count"]),
                        "3": formatLang(self.env, data["grand_totals"]["pending"], currency_obj=data["currency"]),
                    },
                    attachments=attachment,
                    numbers=[phone],
                )
                channels.append(_("WhatsApp"))
            if email:
                template.send_mail(
                    agent.id,
                    force_send=True,
                    email_values={
                        "partner_ids": agent.partner_id.ids,
                        "attachment_ids": [(4, attachment.id)],
                    },
                )
                channels.append(_("Email"))
            self._log_statement(agent, data, attachment, channels)
            sent.append(agent.name)

        if not sent:
            raise UserError(_(
                "Nothing was sent: none of the agents with pending bills has a WhatsApp number / email "
                "for the selected channel(s). Add it on the agent's contact."
            ))
        message = _("Statement sent to %(count)s agent(s).", count=len(sent))
        if skipped:
            message += " " + _("Skipped (no WhatsApp number / email): %(names)s", names=", ".join(skipped))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Agent Statement"),
                "message": message,
                "type": "warning" if skipped else "success",
                "sticky": bool(skipped),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }
