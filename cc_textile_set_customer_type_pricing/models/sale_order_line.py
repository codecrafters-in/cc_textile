from odoo import models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _get_combo_item_display_price(self):
        self.ensure_one()
        option = self.product_template_id.cc_textile_set_option_id
        combo_line = self._get_linked_line()
        textile_set = combo_line.product_template_id.cc_textile_set_id
        if (
            self.combo_item_id
            and option
            and textile_set
            and option.set_id == textile_set
            and option.combo_item_id == self.combo_item_id
        ):
            rule = self.pricelist_item_id
            if option._cc_textile_is_exact_option_price_rule(rule):
                return self._get_pricelist_price()
        return super()._get_combo_item_display_price()
