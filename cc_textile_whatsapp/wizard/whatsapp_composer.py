from ast import literal_eval

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

MAX_FREE_TEXT = 5


class CcWpComposer(models.TransientModel):
    _name = "cc.wp.composer"
    _description = "WhatsApp Composer"

    res_model = fields.Char(string="Document Model", required=True)
    res_ids = fields.Char(string="Document IDs", required=True)
    batch_mode = fields.Boolean()

    report_id = fields.Many2one(
        "cc.wp.reports", string="Report", required=True,
        domain="[('model', '=', res_model)]",
    )
    phone = fields.Char(string="Recipient", compute="_compute_phone")
    preview = fields.Html(compute="_compute_preview", sanitize=False)

    free_text_count = fields.Integer(compute="_compute_free_text")
    free_text_1 = fields.Char()
    free_text_2 = fields.Char()
    free_text_3 = fields.Char()
    free_text_4 = fields.Char()
    free_text_5 = fields.Char()

    # ------------------------------------------------------------------
    # Defaults
    # ------------------------------------------------------------------
    @api.model
    def default_get(self, fields_list):
        result = super().default_get(fields_list)
        context = self.env.context
        res_model = context.get("active_model")
        if res_model:
            result["res_model"] = res_model
            active_ids = context.get("active_ids") or (
                [context["active_id"]] if context.get("active_id") else []
            )
            result["res_ids"] = repr(active_ids)
            result["batch_mode"] = len(active_ids) > 1
            report = self.env["cc.wp.reports"].search(
                [("model", "=", res_model)]
            )._usable_for_model(res_model)[:1]
            if not report:
                raise UserError(
                    _("No WhatsApp report is configured for %s. "
                      "Create one under WhatsApp > Reports.", res_model)
                )
            result["report_id"] = report.id
        return result

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    def _records(self):
        self.ensure_one()
        if not self.res_model or not self.res_ids:
            return self.env[self.res_model or "cc.wp.composer"].browse()
        return self.env[self.res_model].browse(literal_eval(self.res_ids)).exists()

    def _free_text_variables(self):
        self.ensure_one()
        return self.report_id.variable_ids.filtered(
            lambda v: v.line_type == "body" and v.field_type == "free_text"
        ).sorted(key=lambda v: v._sort_key())[:MAX_FREE_TEXT]

    @api.depends("report_id")
    def _compute_free_text(self):
        for composer in self:
            composer.free_text_count = len(composer._free_text_variables())

    @api.onchange("report_id")
    def _onchange_report_defaults(self):
        variables = self._free_text_variables()
        for index in range(1, MAX_FREE_TEXT + 1):
            variable = variables[index - 1] if index <= len(variables) else False
            self[f"free_text_{index}"] = variable.demo_value if variable else False

    def _free_text_values(self):
        self.ensure_one()
        values = {}
        for index, variable in enumerate(self._free_text_variables(), start=1):
            values[variable.name] = self[f"free_text_{index}"]
        return values

    @api.depends("report_id", "res_ids", "free_text_1", "free_text_2", "free_text_3",
                 "free_text_4", "free_text_5")
    def _compute_phone(self):
        for composer in self:
            records = composer._records()
            composer.phone = (
                composer.report_id._resolve_number(records[:1]) if composer.report_id and records else False
            )

    @api.depends("report_id", "res_ids", "free_text_1", "free_text_2", "free_text_3",
                 "free_text_4", "free_text_5")
    def _compute_preview(self):
        for composer in self:
            records = composer._records()
            if not composer.report_id or not records:
                composer.preview = False
                continue
            rendered = composer.report_id._render(records[:1], composer._free_text_values())
            body_html = (rendered["body"] or "").replace("\n", "<br/>")
            composer.preview = Markup("<blockquote>%s</blockquote>") % Markup(body_html)

    # ------------------------------------------------------------------
    # Action
    # ------------------------------------------------------------------
    def action_send(self):
        self.ensure_one()
        records = self._records()
        if not records:
            raise UserError(_("No records to send to."))
        self.report_id.send(records, values=self._free_text_values())
        return {"type": "ir.actions.act_window_close"}
