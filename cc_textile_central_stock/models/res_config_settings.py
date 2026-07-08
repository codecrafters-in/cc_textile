from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_central_warehouse_id = fields.Many2one(
        "stock.warehouse",
        string="Central Stock Warehouse",
        config_parameter="cc_textile_central_stock.central_warehouse_id",
        help="Parent-company warehouse that fulfils stock for branch-company sale "
        "orders. Backend orders whose company differs from this warehouse's "
        "company reserve and deliver from here while invoicing in their own "
        "branch company. Leave empty to disable the behaviour.",
    )
