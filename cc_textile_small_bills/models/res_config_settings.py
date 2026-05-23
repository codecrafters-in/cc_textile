from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


SMALL_BILLS_ENABLED_PARAM = "cc_textile_small_bills.enabled"


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_small_bills_enabled = fields.Boolean(
        string="Small Bills Register",
        config_parameter=SMALL_BILLS_ENABLED_PARAM,
    )

    @api.model
    def _cc_textile_small_bills_enabled(self):
        value = self.env["ir.config_parameter"].sudo().get_param(SMALL_BILLS_ENABLED_PARAM)
        return value in (True, "True", "true", "1", "yes")

    @api.model
    def _cc_textile_init_small_bills_disabled_default(self):
        parameter = self.env["ir.config_parameter"].sudo().search([("key", "=", SMALL_BILLS_ENABLED_PARAM)], limit=1)
        if not parameter:
            self.env["ir.config_parameter"].sudo().set_param(SMALL_BILLS_ENABLED_PARAM, "0")

    @api.model
    def _cc_textile_ensure_small_bills_enabled(self):
        if not self._cc_textile_small_bills_enabled():
            raise UserError(_("Enable Small Bills Register from Sales settings before using small bills."))

    @api.model
    def _cc_textile_sync_small_bill_ui_group(self):
        enabled = self._cc_textile_small_bills_enabled()
        small_bill_group = self.env.ref("cc_textile_small_bills.group_small_bills_enabled", raise_if_not_found=False)
        sales_group = self.env.ref("sales_team.group_sale_salesman", raise_if_not_found=False)

        if small_bill_group and sales_group:
            if enabled:
                sales_group.sudo().write({"implied_ids": [Command.link(small_bill_group.id)]})
            else:
                sales_group.sudo().write({"implied_ids": [Command.unlink(small_bill_group.id)]})
                small_bill_group.sudo().write({"user_ids": [Command.clear()]})

        menus = self.env["ir.ui.menu"]
        for xml_id in ("cc_textile_small_bills.menu_small_bills", "cc_textile_small_bills.menu_small_invoices"):
            menu = self.env.ref(xml_id, raise_if_not_found=False)
            if menu:
                menus |= menu
        if menus:
            menus.sudo().write({"active": enabled})

    def set_values(self):
        result = super().set_values()
        self._cc_textile_sync_small_bill_ui_group()
        return result
