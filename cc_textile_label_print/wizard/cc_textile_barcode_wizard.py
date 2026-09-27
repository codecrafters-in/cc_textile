from odoo import models


class CCTextileBarcodeWizard(models.TransientModel):
    _inherit = "cc.textile.barcode.wizard"

    def _label_action_for_lines(self, lines):
        action = super()._label_action_for_lines(lines)
        action["context"] = dict(action.get("context", {}), default_print_format="yh_qr")
        return action
