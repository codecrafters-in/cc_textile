from odoo import _, models
from odoo.exceptions import UserError


PROTECTED_MODULE = "cc_textile_license_guard"


class IrModuleModule(models.Model):
    _inherit = "ir.module.module"

    def _cc_textile_license_guard_contains_guard(self):
        return any(module.name == PROTECTED_MODULE for module in self)

    def _cc_textile_license_guard_check_module_operation(self, operation):
        if self._cc_textile_license_guard_contains_guard() and operation in ("uninstall", "remove"):
            raise UserError(_("The CC Textile License Guard cannot be uninstalled from the Odoo backend."))

    def button_install(self):
        self._cc_textile_license_guard_check_module_operation("install")
        return super().button_install()

    def button_immediate_install(self):
        self._cc_textile_license_guard_check_module_operation("install")
        return super().button_immediate_install()

    def button_upgrade(self):
        self._cc_textile_license_guard_check_module_operation("upgrade")
        return super().button_upgrade()

    def button_immediate_upgrade(self):
        self._cc_textile_license_guard_check_module_operation("upgrade")
        return super().button_immediate_upgrade()

    def button_uninstall(self):
        self._cc_textile_license_guard_check_module_operation("uninstall")
        return super().button_uninstall()

    def button_immediate_uninstall(self):
        self._cc_textile_license_guard_check_module_operation("uninstall")
        return super().button_immediate_uninstall()

    def button_uninstall_wizard(self):
        self._cc_textile_license_guard_check_module_operation("uninstall")
        return super().button_uninstall_wizard()

    def module_uninstall(self):
        self._cc_textile_license_guard_check_module_operation("uninstall")
        return super().module_uninstall()

    def write(self, vals):
        if vals.get("state") in ("to remove", "uninstalled", "uninstallable"):
            self._cc_textile_license_guard_check_module_operation("remove")
        return super().write(vals)
