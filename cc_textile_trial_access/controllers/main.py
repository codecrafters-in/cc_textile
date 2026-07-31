from odoo.exceptions import UserError
from odoo.http import request, route

from odoo.addons.cc_textile_website_order_now.controllers.main import WebsiteSaleOrderNow
from odoo.addons.website_sale.controllers.cart import Cart


def cc_textile_trial_visitor():
    """The current visitor's partner when they are browsing on a trial.

    Falsy for everyone else, so the guards below only ever bite the previewing
    customer. The rule itself lives on ``website`` so the templates and these
    controllers can never drift apart.
    """
    if not request or not getattr(request, "website", False):
        return False
    return request.website.cc_textile_trial_visitor()


class CartTrialAccess(Cart):
    """Server-side half of browse-only access.

    The Add to Cart button is hidden for trial visitors, but hiding a button is
    not access control -- a crafted request would otherwise still fill a cart.
    This is the guard that actually holds.
    """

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
        if cc_textile_trial_visitor():
            raise UserError(request.website.cc_textile_trial_notice())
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

    @route()
    def update_cart(self, line_id, quantity, product_id=None, **kwargs):
        # Line quantities are changed here without going through add_to_cart, so
        # a cart left over from before the trial would otherwise still be growable.
        if cc_textile_trial_visitor():
            raise UserError(request.website.cc_textile_trial_notice())
        return super().update_cart(line_id, quantity, product_id=product_id, **kwargs)


class WebsiteSaleTrialAccess(WebsiteSaleOrderNow):

    @route()
    def cc_textile_order_now_confirm(self, **post):
        # A cart built before the trial started (or before an approval was
        # withdrawn) must not be confirmable during the preview.
        if cc_textile_trial_visitor():
            return request.redirect("/shop/cart")
        return super().cc_textile_order_now_confirm(**post)

    @route()
    def shop_payment(self, **post):
        if cc_textile_trial_visitor():
            return request.redirect("/shop/cart")
        return super().shop_payment(**post)
