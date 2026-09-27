from odoo import api, fields, models

DEFAULT_LABEL_PREFIXES = {
    "wholesaler": ("W", 10),
    "retailer": ("R", 20),
}


class CCTextileCustomerType(models.Model):
    _inherit = "cc.textile.customer.type"

    cc_textile_label_prefix = fields.Char(
        string="Label Prefix",
        help="Printed before this customer type's coded price on YH labels "
             "(e.g. W for wholesaler). Leave empty to keep this price off the label.",
    )
    cc_textile_label_sequence = fields.Integer(string="Label Order", default=10)

    @api.model
    def _cc_textile_label_init_prefixes(self):
        """Seed W / R prefixes on the standard types, without overwriting edits."""
        for customer_type in self.with_context(active_test=False).search([
            ("code", "in", list(DEFAULT_LABEL_PREFIXES)),
            ("cc_textile_label_prefix", "=", False),
        ]):
            prefix, sequence = DEFAULT_LABEL_PREFIXES[customer_type.code]
            customer_type.write({
                "cc_textile_label_prefix": prefix,
                "cc_textile_label_sequence": sequence,
            })
