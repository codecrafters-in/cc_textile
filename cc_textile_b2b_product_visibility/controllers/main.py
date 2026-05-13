from werkzeug.exceptions import NotFound

from odoo.exceptions import UserError
from odoo.http import request, route
from odoo.tools.translate import _

from odoo.addons.website_sale.controllers.cart import Cart
from odoo.addons.website_sale.controllers.main import WebsiteSale
from odoo.addons.website_sale.controllers.product_configurator import (
    WebsiteSaleProductConfiguratorController,
)
from odoo.addons.website_sale.controllers.variant import WebsiteSaleVariantController


class WebsiteSaleB2BProductVisibility(WebsiteSale):

    def _cc_textile_check_product_visibility(self, product):
        if not product._cc_textile_is_visible_for_current_website_customer():
            raise NotFound()

    @route()
    def product(self, product, category=None, pricelist=None, **kwargs):
        self._cc_textile_check_product_visibility(product)
        return super().product(product, category=category, pricelist=pricelist, **kwargs)

    @route()
    def old_product(self, product, category="", **kwargs):
        self._cc_textile_check_product_visibility(product)
        return super().old_product(product, category=category, **kwargs)

    @route()
    def product_document(self, product_template, document_id):
        self._cc_textile_check_product_visibility(product_template)
        return super().product_document(product_template, document_id)


class CartB2BProductVisibility(Cart):

    @route()
    def cart(self, id=None, access_token=None, revive_method="", **post):
        if request.cart:
            request.cart._cc_textile_remove_unavailable_visibility_lines()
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
            if product and not product.product_tmpl_id._cc_textile_is_visible_for_current_website_customer():
                raise UserError(_(
                    "%s is not available for your customer profile.",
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


class WebsiteSaleVariantB2BProductVisibility(WebsiteSaleVariantController):

    def _cc_textile_check_product_template_visibility(self, product_template_id):
        product_template = request.env["product.template"].browse(
            int(product_template_id)
        ).exists()
        if product_template and not product_template._cc_textile_is_visible_for_current_website_customer():
            raise UserError(_(
                "%s is not available for your customer profile.",
                product_template.display_name,
            ))

    @route()
    def get_combination_info_website(
        self,
        product_template_id,
        product_id,
        combination,
        add_qty,
        uom_id=None,
        **kwargs,
    ):
        if product_template_id:
            self._cc_textile_check_product_template_visibility(product_template_id)
        return super().get_combination_info_website(
            product_template_id,
            product_id,
            combination,
            add_qty,
            uom_id=uom_id,
            **kwargs,
        )

    @route()
    def create_product_variant(
        self,
        product_template_id,
        product_template_attribute_value_ids,
        **kwargs,
    ):
        if product_template_id:
            self._cc_textile_check_product_template_visibility(product_template_id)
        return super().create_product_variant(
            product_template_id,
            product_template_attribute_value_ids,
            **kwargs,
        )


class WebsiteSaleProductConfiguratorB2BProductVisibility(
    WebsiteSaleProductConfiguratorController
):

    def _get_product_template(self, product_template_id):
        product_template = super()._get_product_template(product_template_id)
        if (
            request.is_frontend
            and product_template
            and not product_template._cc_textile_is_visible_for_current_website_customer()
        ):
            raise UserError(_(
                "%s is not available for your customer profile.",
                product_template.display_name,
            ))
        return product_template

    def _should_show_product(self, product_template, parent_combination):
        return (
            super()._should_show_product(product_template, parent_combination)
            and product_template._cc_textile_is_visible_for_current_website_customer()
        )
