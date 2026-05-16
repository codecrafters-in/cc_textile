from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "cc_textile_license_guard")
class TestCcTextileLicenseGuard(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.guard = cls.env["cc.textile.license.guard"]
        cls.params = cls.env["ir.config_parameter"].sudo()

    def _set_enforcement_enabled(self):
        self.guard._set_license_param("cc_textile_license_guard.enforcement_enabled", "1")

    def test_license_values_are_plain_system_parameters(self):
        expiry = "2026-12-31 23:59:59"

        self.params.set_param("cc_textile_license_guard.internal_user_limit", "7")
        self.params.set_param("cc_textile_license_guard.expiry_date", expiry)

        self.assertEqual(self.guard._get_internal_user_limit(), 7)
        self.assertEqual(fields.Datetime.to_string(self.guard._get_expiry_datetime()), expiry)

    def test_expiry_parameter_blocks_active_license(self):
        self._set_enforcement_enabled()
        expired_at = fields.Datetime.to_string(fields.Datetime.now() - timedelta(days=1))
        self.guard._set_license_param("cc_textile_license_guard.expiry_date", expired_at)

        with self.assertRaises(UserError):
            self.guard.assert_license_active()

    def test_user_limit_blocks_extra_customer_internal_user(self):
        self._set_enforcement_enabled()
        current_count = self.guard._get_internal_user_count()
        self.guard._set_license_param("cc_textile_license_guard.internal_user_limit", current_count)

        with self.assertRaises(UserError):
            self.env["res.users"].create({
                "name": "Blocked Internal User",
                "login": "blocked-internal-user@example.com",
                "email": "blocked-internal-user@example.com",
                "group_ids": [(6, 0, [self.env.ref("base.group_user").id])],
            })

    def test_guard_module_cannot_be_uninstalled_from_backend(self):
        module = self.env["ir.module.module"].search([("name", "=", "cc_textile_license_guard")], limit=1)

        with self.assertRaises(UserError):
            module.button_uninstall()
