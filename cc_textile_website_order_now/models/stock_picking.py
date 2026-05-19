from odoo import _, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def button_validate(self):
        blocked_pickings = self.filtered(
            lambda picking: picking.picking_type_code == "outgoing"
            and picking.sale_id.cc_textile_order_now_requires_approval
            and picking.sale_id.cc_textile_order_now_approval_state != "approved"
        )
        if blocked_pickings:
            order_names = ", ".join(blocked_pickings.sale_id.mapped("name"))
            raise UserError(_(
                "This website order is waiting for approval before delivery can be validated: %s",
                order_names,
            ))
        return super().button_validate()
