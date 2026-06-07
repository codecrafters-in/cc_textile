import secrets

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..tools.interakt_api import InteraktApi, InteraktError


class CcWpAccount(models.Model):
    _name = "cc.wp.account"
    _description = "WhatsApp Account (Interakt)"
    _order = "sequence, id"

    name = fields.Char(required=True, default="Interakt")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one("res.company", string="Company")

    api_key = fields.Char(
        string="Interakt API Key",
        groups="cc_textile_whatsapp.group_cc_whatsapp_admin",
        help="Base64 API key from the Interakt dashboard (Settings > Developer Settings).",
    )
    default_country_code = fields.Char(
        default="+91",
        help="Country dialling code prefixed when a recipient number has no country code.",
    )

    webhook_enabled = fields.Boolean(
        string="Enable Webhook",
        default=False,
        help="Accept Interakt delivery/status callbacks at the URL below. "
        "Leave off if Interakt charges for webhooks or you do not need live statuses.",
    )
    webhook_token = fields.Char(
        groups="cc_textile_whatsapp.group_cc_whatsapp_admin",
        copy=False,
        help="Shared secret required as ?token= on the webhook URL.",
    )
    callback_url = fields.Char(compute="_compute_callback_url")
    debug_logging = fields.Boolean(
        string="Debug Logging",
        help="Log every Interakt request/response to the technical logs.",
    )

    @api.depends("webhook_token")
    def _compute_callback_url(self):
        base_url = self.env["ir.config_parameter"].sudo().get_param("web.base.url")
        for account in self:
            token = account.webhook_token or ""
            account.callback_url = f"{base_url}/cc_whatsapp/webhook?token={token}" if token else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("webhook_token"):
                vals["webhook_token"] = secrets.token_urlsafe(16)
        return super().create(vals_list)

    @api.model
    def _get_default_account(self):
        """Return the account used for outgoing messages (active, first by sequence)."""
        account = self.search(
            [("active", "=", True), ("api_key", "!=", False)], limit=1
        )
        return account or self.search([("active", "=", True)], limit=1)

    def _api(self):
        self.ensure_one()
        return InteraktApi(self)

    def _add_ir_log(self, name, message):
        self.ensure_one()
        self.env["ir.logging"].sudo().create({
            "name": "cc_textile_whatsapp",
            "type": "server",
            "dbname": self.env.cr.dbname,
            "level": "DEBUG",
            "message": f"{name}: {message}",
            "path": "cc_textile_whatsapp",
            "func": name,
            "line": "0",
        })

    def button_reset_webhook_token(self):
        self.ensure_one()
        self.webhook_token = secrets.token_urlsafe(16)

    def button_test_connection(self):
        self.ensure_one()
        if not self.api_key:
            raise UserError(_("Set the Interakt API key first."))
        test_number = self.env.user.partner_id._whatsapp_phone()
        if not test_number:
            raise UserError(_("Add a phone number to your user to run a test message."))
        country_code, phone_number = self.env["cc.wp.reports"]._split_number(test_number)
        try:
            self._api().send_text(country_code, phone_number, _("Interakt connection test from Odoo."))
        except InteraktError as error:
            raise UserError(
                _("Connection failed: %s", error)
                + _("\n\nNote: free-text messages only deliver inside an open 24h session.")
            )
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "title": _("Interakt"),
                "message": _("Test request accepted by Interakt."),
                "sticky": False,
            },
        }
