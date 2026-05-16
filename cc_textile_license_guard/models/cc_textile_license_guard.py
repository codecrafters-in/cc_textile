from datetime import datetime, time

from odoo import api, fields, models, _
from odoo.exceptions import UserError


class CcTextileLicenseGuard(models.AbstractModel):
    _name = "cc.textile.license.guard"
    _description = "CC Textile License Guard Helpers"

    @api.model
    def _get_license_param(self, key, default=False):
        self.env["ir.config_parameter"].flush_model(["key", "value"])
        self.env.cr.execute("SELECT value FROM ir_config_parameter WHERE key = %s", [key])
        result = self.env.cr.fetchone()
        return result[0] if result else default

    @api.model
    def _set_license_param(self, key, value):
        return self.env["ir.config_parameter"].sudo().set_param(key, value)

    @api.model
    def _is_enforcement_enabled(self):
        return self._get_license_param(
            "cc_textile_license_guard.enforcement_enabled",
            "1",
        ) not in ("0", "false", "False")

    @api.model
    def _get_internal_user_limit(self):
        raw_limit = self._get_license_param("cc_textile_license_guard.internal_user_limit", "10")
        try:
            return max(int(raw_limit or 0), 0)
        except ValueError:
            return 10

    @api.model
    def _get_internal_user_count(self):
        return self.env["res.users"].sudo().search_count([("active", "=", True), ("share", "=", False)])

    @api.model
    def _get_expiry_datetime(self):
        raw_value = self._get_license_param("cc_textile_license_guard.expiry_date")
        if not raw_value:
            return False
        try:
            return fields.Datetime.to_datetime(raw_value)
        except ValueError:
            expiry_date = fields.Date.to_date(raw_value)
            return datetime.combine(expiry_date, time.max) if expiry_date else False

    @api.model
    def _is_expired(self):
        if not self._is_enforcement_enabled():
            return False
        expiry_datetime = self._get_expiry_datetime()
        return bool(expiry_datetime and expiry_datetime < fields.Datetime.now())

    @api.model
    def _check_expiry(self):
        if self._is_expired():
            raise UserError(_("This Odoo instance has expired. Please contact CodeCrafters to renew access."))

    @api.model
    def _check_user_limit(self, extra_internal_users=0):
        if not self._is_enforcement_enabled():
            return
        limit = self._get_internal_user_limit()
        if not limit:
            return
        count = self._get_internal_user_count() + extra_internal_users
        if count > limit:
            raise UserError(_(
                "This license allows %(limit)s internal users. "
                "There are currently %(count)s active customer internal users.",
                limit=limit,
                count=count,
            ))

    @api.model
    def assert_license_active(self):
        self._check_expiry()
        self._check_user_limit()
