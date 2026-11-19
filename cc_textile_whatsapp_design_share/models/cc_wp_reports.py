from odoo import models


class CcWpReports(models.Model):
    _inherit = "cc.wp.reports"

    def _build_payload(self, number, var_values, attachment=None):
        result = super()._build_payload(number, var_values, attachment=attachment)
        # ``fileName`` only belongs to document headers; an image header
        # carries just the public URL.
        if self.header_type == "image" and attachment is not None:
            template = result["payload"].get("template")
            if template:
                template.pop("fileName", None)
        return result
