from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang


class CcTextileAgentStatementWizard(models.TransientModel):
    _name = "cc.textile.agent.statement.wizard"
    _description = "Agent Outstanding Statement"

    agent_ids = fields.Many2many("cc.textile.agent", string="Agents", required=True)
    include_invoices = fields.Boolean(string="Invoices", default=True)
    include_small_bills = fields.Boolean(string="Order Form (Small Bills)")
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
            data = agent._cc_textile_statement_data(scope["include_invoices"], scope["include_small_bills"])
            if data["customers"]:
                result.append((agent, data))
        if not result:
            raise UserError(_("The selected agent(s) have no pending bills in the selected section(s)."))
        return result

    def _report_with_scope(self):
        scope = self._get_scope()
        return self.env.ref("cc_textile_agent_statement.action_report_agent_statement").with_context(
            cc_agent_stmt_include_invoices=scope["include_invoices"],
            cc_agent_stmt_include_small_bills=scope["include_small_bills"],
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
