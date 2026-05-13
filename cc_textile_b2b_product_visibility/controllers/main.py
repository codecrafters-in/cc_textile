from werkzeug.exceptions import NotFound

from odoo.exceptions import UserError
from odoo.http import request, route
from odoo.tools.translate import _

from odoo.addons.website_sale.controllers.cart import Cart
from odoo.addons.website_sale.controllers.main import WebsiteSale


class WebsiteSaleB2BProductVisibility(WebsiteSale):

    def _cc_textile_check_product_visibility(self, product):
        if not product._cc_textile_is_visible_for_current_customer_type():
            raise NotFound()

    @route()
    def product(self, product, category=None, pricelist=None, **kwargs):
        self._cc_textile_check_product_visibility(product)
        return super().product(product, category=category, pricelist=pricelist, **kwargs)

    @route()
    def old_product(self, product, category="", **kwargs):
        self._cc_textile_check_product_visibility(product)
        return super().old_product(product, category=category, **kwargs)


class CartB2BProductVisibility(Cart):

    @route()
    def cart(self, id=None, access_token=None, revive_method="", **post):
        if request.cart:
            request.cart._cc_textile_remove_unavailable_customer_type_lines()
        return super().cart(
            id=id,
            access_token=access_token,
            revive_method=revive_method,
            **post,
        )

    @route()
    def add_to_cart(
        self,
        product_template_id,
        product_id,
        quantity=1.0,
        uom_id=None,
        product_custom_attribute_values=None,
        no_variant_attribute_value_ids=None,
        linked_products=None,
        **kwargs,
    ):
        for product_data in linked_products or []:
            if not product_data.get("combo_item_id") or not product_data.get("product_id"):
                continue
            product = request.env["product.product"].sudo().browse(
                product_data["product_id"]
            ).exists()
            if product and not product.product_tmpl_id._cc_textile_is_visible_for_current_customer_type():
                raise UserError(_(
                    "%s is not available for your customer type.",
                    product.display_name,
                ))

        return super().add_to_cart(
            product_template_id,
            product_id,
            quantity=quantity,
            uom_id=uom_id,
            product_custom_attribute_values=product_custom_attribute_values,
            no_variant_attribute_value_ids=no_variant_attribute_value_ids,
            linked_products=linked_products,
            **kwargs,
        )
