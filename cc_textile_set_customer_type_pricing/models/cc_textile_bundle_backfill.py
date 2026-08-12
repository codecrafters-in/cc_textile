from odoo import api, models


class CcTextileBundle(models.Model):
    _inherit = 'cc.textile.bundle'

    @api.model
    def _cc_textile_backfill_phases(self):
        return super()._cc_textile_backfill_phases() + [
            ('ct_price', self._cc_textile_backfill_ct_prices),
        ]

    @api.model
    def _cc_textile_backfill_ct_prices(self, ctx):
        """Seed ``list_price`` on kits priced only through customer types.

        Kits built before the composer derived a base price carry their real
        prices solely as fixed-price rules on pricelists -- usually the
        customer-type ones, but rules from before the managed flag existed or
        added by hand count just the same -- leaving ``list_price`` at 0,
        which is what the website price filter and every pricelist fallback
        read. The highest fixed rule becomes the base price: the same rule
        the composer now applies live, and the one value that never undercuts
        any price a customer actually pays.

        Only kits at exactly 0 are touched; a base price someone set on
        purpose, however the kit was built, is theirs. Kits with no usable
        rule stay at 0 (nothing to derive from).
        """
        kits = self._cc_textile_backfill_batch('ct_price', [
            ('kind', 'in', ('set', 'bundle')),
            ('product_tmpl_id', '!=', False),
            ('product_tmpl_id.list_price', '=', 0.0),
        ])
        if not kits:
            return 0
        templates = kits.product_tmpl_id
        # Any product-targeted fixed rule counts, managed or not: rules from
        # before the managed flag existed price these kits just as surely.
        # Both rule shapes carry product_tmpl_id: template-level rules
        # ('1_product') and variant-level ones from the bundle form wizard
        # ('0_product_variant'), so applied_on is deliberately not filtered.
        rules = self.env['product.pricelist.item'].search([
            ('compute_price', '=', 'fixed'),
            ('product_tmpl_id', 'in', templates.ids),
            ('fixed_price', '>', 0),
            ('pricelist_id.active', '=', True),
        ])
        best = {}
        for rule in rules:
            template = rule.product_tmpl_id
            # The base price must reflect what the product ordinarily sells
            # for. A quantity break is a bulk deal, a dated rule is a promo
            # window, and a rule priced in another currency is not comparable
            # without conversion -- deriving from any of those is worse than
            # leaving the kit for the composer to fix on its next edit.
            if rule.min_quantity > 1:
                continue
            if rule.date_start or rule.date_end:
                continue
            if rule.pricelist_id.currency_id != template.currency_id:
                continue
            if rule.fixed_price > best.get(template.id, 0.0):
                best[template.id] = rule.fixed_price
        for template in templates:
            price = best.get(template.id)
            if price:
                template.list_price = price
        # The whole batch counts as processed even when nothing was written:
        # the cursor has moved past these kits and the phase must drain.
        return len(kits)
