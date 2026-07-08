from odoo import api, models


class CcTextileBundleComposer(models.TransientModel):
    _inherit = "cc.textile.bundle.composer"

    @api.model
    def _cc_textile_composer_customer_types(self):
        """Expose active customer types that can actually store a price.

        A customer-type price is a fixed-price ``product.pricelist.item`` on the
        type's pricelist, so a type with no pricelist is skipped -- there is
        nowhere to write its price. Rendered as customer-type columns in the
        bundle composer.
        """
        customer_types = self.env["cc.textile.customer.type"].search([("active", "=", True)])
        return [
            {
                "id": customer_type.id,
                "name": customer_type.display_name,
                "currency_symbol": (
                    customer_type.pricelist_id.currency_id.symbol
                    or self.env.company.currency_id.symbol
                    or ""
                ),
            }
            for customer_type in customer_types
            if customer_type.pricelist_id
        ]

    @api.model
    def _cc_textile_composer_set_ct_prices(self, textile_set):
        """Existing set's effective price per customer type, keyed by type id.

        Seeds the bundle roll-up when an existing set is added: reads the set
        product's current price on each customer type's pricelist, falling back
        to its ``list_price`` when the pricelist carries no specific rule.
        """
        customer_types = self.env["cc.textile.customer.type"].search([
            ("active", "=", True),
            ("pricelist_id", "!=", False),
        ])
        template = textile_set.product_tmpl_id
        if not template or not customer_types:
            return {}

        prices_by_pricelist = template._cc_textile_effective_customer_type_prices(
            customer_types.pricelist_id
        )
        result = {}
        for customer_type in customer_types:
            price, _rule = prices_by_pricelist.get(
                customer_type.pricelist_id.id, (template.list_price, False)
            )
            result[customer_type.id] = price if price is not False else template.list_price
        return result

    @api.model
    def _cc_textile_composer_after_create(self, build_result, payload):
        """Write managed customer-type pricelist rules for the created chain.

        For every active customer type with a pricelist, apply the price the user
        entered/rolled-up in the composer at each level: the bundle template, each
        newly created set template, and each new-set garment variant. Existing
        sets are left untouched -- they only feed the bundle-level total.
        """
        super()._cc_textile_composer_after_create(build_result, payload)

        customer_types = self.env["cc.textile.customer.type"].search([
            ("active", "=", True),
            ("pricelist_id", "!=", False),
        ])
        if not customer_types:
            return

        bundle = build_result.get("bundle")
        bundle_prices = payload.get("bundle_ct_prices") or {}
        for customer_type in customer_types:
            price = self._cc_textile_parse_ct_price(bundle_prices.get(str(customer_type.id)))
            if price is None:
                continue
            bundle.product_tmpl_id._cc_textile_apply_customer_type_price(customer_type, price)

        for set_result in build_result.get("sets", []):
            set_payload = set_result.get("payload") or {}
            if (set_payload.get("mode") or "new") == "existing":
                continue

            set_bundle = set_result.get("set_bundle")
            set_prices = set_payload.get("set_ct_prices") or {}
            for customer_type in customer_types:
                price = self._cc_textile_parse_ct_price(set_prices.get(str(customer_type.id)))
                if price is None:
                    continue
                set_bundle.product_tmpl_id._cc_textile_apply_customer_type_price(customer_type, price)

            for component_result in set_result.get("components", []):
                variant = component_result.get("variant")
                component_prices = (component_result.get("payload") or {}).get("ct_prices") or {}
                for customer_type in customer_types:
                    price = self._cc_textile_parse_ct_price(
                        component_prices.get(str(customer_type.id))
                    )
                    if price is None:
                        continue
                    variant._cc_textile_apply_customer_type_price(customer_type, price)

    @api.model
    def _cc_textile_parse_ct_price(self, value):
        """Coerce a composer customer-type price to a non-negative float or None."""
        if value in (None, "", False):
            return None
        try:
            price = float(value)
        except (TypeError, ValueError):
            return None
        if price < 0:
            return None
        return price
