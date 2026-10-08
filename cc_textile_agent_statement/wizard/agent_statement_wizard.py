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
        """Excel workbook: a Summary sheet (one row per customer) and one sheet per
        agent listing every pending bill, with filters so it can be sorted by Days."""
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {"in_memory": True})
        title = book.add_format({"bold": True, "font_size": 14})
        label = book.add_format({"font_color": "#6b7280"})
        bold = book.add_format({"bold": True})
        head = book.add_format({"bold": True, "bg_color": "#f3f4f6", "bottom": 1, "text_wrap": True,
                                "valign": "vcenter"})
        head_num = book.add_format({"bold": True, "bg_color": "#f3f4f6", "bottom": 1, "align": "right",
                                    "valign": "vcenter"})
        date = book.add_format({"num_format": "dd-mm-yyyy", "align": "left"})
        money = book.add_format({"num_format": "#,##0.00"})
        money_pending = book.add_format({"num_format": "#,##0.00", "bold": True, "font_color": "#b42318"})
        not_due = book.add_format({"font_color": "#15803d", "align": "right"})
        not_due_text = self.env._("Not due")
        total_label = book.add_format({"bold": True, "top": 1})
        total_int = book.add_format({"bold": True, "top": 1})
        total_money = book.add_format({"bold": True, "top": 1, "num_format": "#,##0.00"})
        total_pending = book.add_format({"bold": True, "top": 1, "num_format": "#,##0.00",
                                         "font_color": "#b42318"})
        scope = self._get_scope()
        today = fields.Date.context_today(self)
        sections = " + ".join(filter(None, [
            scope["include_invoices"] and self.env._("Invoices"),
            scope["include_small_bills"] and self.env._("Order Form"),
        ]))

        def write_header(sheet, heading, agent_name=None):
            sheet.write(0, 0, heading, title)
            row = 1
            if agent_name:
                sheet.write(row, 0, self.env._("Agent"), label)
                sheet.write(row, 1, agent_name, bold)
                row += 1
            sheet.write(row, 0, self.env._("Statement date"), label)
            sheet.write_datetime(row, 1, fields.Datetime.to_datetime(today), date)
            sheet.write(row + 1, 0, self.env._("Pending bills"), label)
            sheet.write(row + 1, 1, sections)
            days_label = self.env["cc.textile.agent"]._cc_textile_overdue_label(scope["min_days"], scope["max_days"])
            if days_label:
                sheet.write(row + 2, 0, self.env._("Filter"), label)
                sheet.write(row + 2, 1, days_label)
            return row + 4

        def write_totals(sheet, row, first, last, int_cols, money_cols, values):
            sheet.write(row, 0, self.env._("Grand Total"), total_label)
            for col in range(1, max(int_cols + money_cols) + 1):
                if col not in int_cols and col not in money_cols:
                    sheet.write_blank(row, col, None, total_label)
            for col in int_cols + money_cols:
                letter = xl_col_to_name(col)
                fmt = total_int if col in int_cols else (total_pending if col == money_cols[-1] else total_money)
                sheet.write_formula(row, col, "=SUBTOTAL(9,%s%d:%s%d)" % (letter, first + 1, letter, last + 1),
                                    fmt, values[col])

        # Summary: one row per customer of every agent.
        summary = book.add_worksheet(self.env._("Summary"))
        row = write_header(summary, self.env._("Agent Outstanding Statement"))
        columns = [self.env._("Agent"), self.env._("Customer"), self.env._("City"), self.env._("Bills"), self.env._("Most overdue (days)"),
                   self.env._("Total"), self.env._("Received"), self.env._("Pending")]
        for col, name in enumerate(columns):
            summary.write(row, col, name, head_num if col >= 3 else head)
        first = row + 1
        totals = {3: 0, 5: 0.0, 6: 0.0, 7: 0.0}
        for agent, data in pending:
            for customer in data["customers"]:
                rows = customer["invoices"] + customer["small_bills"]
                row += 1
                summary.write(row, 0, agent.partner_id.name or agent.name)
                summary.write(row, 1, customer["partner"].name)
                summary.write(row, 2, customer["partner"].city or "")
                summary.write_number(row, 3, len(rows))
                if all(r["not_due"] for r in rows):
                    summary.write(row, 4, not_due_text, not_due)
                else:
                    summary.write_number(row, 4, max(r["days"] for r in rows))
                summary.write_number(row, 5, customer["totals"]["total"], money)
                summary.write_number(row, 6, customer["totals"]["received"], money)
                summary.write_number(row, 7, customer["totals"]["pending"], money_pending)
                totals[3] += len(rows)
                for col, key in ((5, "total"), (6, "received"), (7, "pending")):
                    totals[col] += customer["totals"][key]
        summary.autofilter(first - 1, 0, row, len(columns) - 1)
        write_totals(summary, row + 1, first, row, [3], [5, 6, 7], totals)
        summary.freeze_panes(first, 0)
        for col, width in enumerate((24, 30, 14, 8, 12, 15, 15, 15)):
            summary.set_column(col, col, width)

        # One sheet per agent with every bill.
        used = {self.env._("Summary").lower()}
        columns = [self.env._("Customer"), self.env._("City"), self.env._("GSTIN"), self.env._("Type"),
                   self.env._("Bill Date"), self.env._("Bill No."), self.env._("Reference"), self.env._("Due Date"),
                   self.env._("Last Payment"), self.env._("Overdue (days)"), self.env._("Total"),
                   self.env._("Received"), self.env._("Pending")]
        for agent, data in pending:
            name = re.sub(r"[\[\]:*?/\\']", " ", agent.partner_id.name or agent.name or self.env._("Agent")).strip()[:28]
            sheet_name, n = name or self.env._("Agent"), 2
            while sheet_name.lower() in used:
                sheet_name, n = "%s %d" % (name[:27], n), n + 1
            used.add(sheet_name.lower())
            sheet = book.add_worksheet(sheet_name)
            row = write_header(sheet, self.env._("Agent Outstanding Statement"), agent.partner_id.name or agent.name)
            for col, name in enumerate(columns):
                sheet.write(row, col, name, head_num if col >= 9 else head)
            first = row + 1
            totals = {10: 0.0, 11: 0.0, 12: 0.0}
            for customer in data["customers"]:
                partner = customer["partner"]
                for kind, rows in ((self.env._("Invoice"), customer["invoices"]),
                                   (self.env._("Order Form"), customer["small_bills"])):
                    for bill in rows:
                        row += 1
                        sheet.write(row, 0, partner.name)
                        sheet.write(row, 1, partner.city or "")
                        sheet.write(row, 2, partner.vat or "")
                        sheet.write(row, 3, kind)
                        for col, key in ((4, "date"), (7, "due_date"), (8, "payment_date")):
                            if bill[key]:
                                sheet.write_datetime(row, col, fields.Datetime.to_datetime(bill[key]), date)
                        sheet.write(row, 5, bill["number"])
                        sheet.write(row, 6, bill["ref"])
                        if bill["not_due"]:
                            sheet.write(row, 9, not_due_text, not_due)
                        else:
                            sheet.write_number(row, 9, bill["days"])
                        sheet.write_number(row, 10, bill["total"], money)
                        sheet.write_number(row, 11, bill["received"], money)
                        sheet.write_number(row, 12, bill["pending"], money_pending)
                        for col, key in ((10, "total"), (11, "received"), (12, "pending")):
                            totals[col] += bill[key]
            sheet.autofilter(first - 1, 0, row, len(columns) - 1)
            write_totals(sheet, row + 1, first, row, [], [10, 11, 12], totals)
            sheet.freeze_panes(first, 1)
            for col, width in enumerate((30, 14, 17, 11, 12, 18, 18, 12, 13, 10, 15, 15, 15)):
                sheet.set_column(col, col, width)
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
