from odoo import fields, models


class CcWpReportsVariable(models.Model):
    _name = "cc.wp.reports.variable"
    _description = "WhatsApp Report Variable"
    _order = "line_type, sequence, id"

    report_id = fields.Many2one(
        "cc.wp.reports", string="Report", required=True, ondelete="cascade"
    )
    name = fields.Char(
        required=True,
        help="Placeholder token without braces, e.g. '1' for {{1}} (Interakt body) "
        "or 'name'/'code' for a free-text {{name}} placeholder.",
    )
    sequence = fields.Integer(default=10)
    line_type = fields.Selection(
        [
            ("body", "Body"),
            ("header", "Header"),
            ("button", "Button"),
            ("none", "Preview Only"),
        ],
        default="body",
        required=True,
        help="Where the value is injected in the Interakt payload. "
        "'Preview Only' renders in the body text but is not sent as a template value.",
    )
    field_type = fields.Selection(
        [
            ("free_text", "Free Text"),
            ("field", "Field"),
            ("user_name", "Current User Name"),
            ("user_phone", "Current User Phone"),
            ("portal_url", "Portal/Website URL"),
            ("portal_path", "Record Portal Link"),
        ],
        default="free_text",
        required=True,
        string="Value Type",
    )
    field_name = fields.Char(
        string="Field Path",
        help="Dotted field path on the report model, e.g. 'partner_id.name'. Used when Value Type is Field.",
    )
    demo_value = fields.Char(string="Default / Demo Value")

    def _sort_key(self):
        self.ensure_one()
        if (self.name or "").isdigit():
            return (0, int(self.name))
        return (1, self.sequence)

    def _get_value(self, record, extra):
        """Resolve a single variable to its rendered string value."""
        self.ensure_one()
        extra = extra or {}
        # Runtime values injected by the caller (e.g. an OTP code) win over
        # everything -- but only when they actually carry something. A blank one
        # used to win too, which masked the default and reached Interakt as an
        # empty body value; WhatsApp drops those and rejects the whole message.
        runtime = extra.get(self.name)
        if self.name in extra and runtime is not None and str(runtime).strip():
            return str(runtime)
        field_type = self.field_type
        if field_type == "free_text":
            return self.demo_value or ""
        if field_type == "user_name":
            return self.env.user.name or ""
        if field_type == "user_phone":
            return self.env.user.partner_id._whatsapp_phone() or ""
        if field_type == "portal_url":
            return self.env["ir.config_parameter"].sudo().get_param("web.base.url") or ""
        if field_type == "portal_path":
            # Absolute, token-bearing portal link for a WhatsApp dynamic URL
            # button registered in Interakt with the "Full URL as a variable"
            # method (``https://api.interakt.ai/cta?redirect={{1}}``). The base
            # is website-aware so it works across multiple website domains.
            if record and hasattr(record, "get_portal_url"):
                record = record.sudo()
                base = record.get_base_url() if hasattr(record, "get_base_url") else ""
                if not base:
                    base = self.env["ir.config_parameter"].sudo().get_param("web.base.url") or ""
                return base + (record.get_portal_url() or "")
            return ""
        if field_type == "field" and self.field_name:
            value = record
            for part in self.field_name.split("."):
                if not value:
                    return ""
                value = value[part] if part in getattr(value, "_fields", {}) else getattr(value, part, "")
            if hasattr(value, "_name"):
                return value.display_name or ""
            return "" if value is False or value is None else str(value)
        return self.demo_value or ""

    def _get_values(self, record, extra=None):
        """Return ``{variable_name: rendered_value}`` for every variable in self."""
        return {var.name: var._get_value(record, extra) for var in self}
