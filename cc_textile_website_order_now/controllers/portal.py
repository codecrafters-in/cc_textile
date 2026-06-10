from odoo import http
from odoo.http import request

from odoo.addons.portal.controllers.portal import pager as portal_pager
from odoo.addons.sale.controllers.portal import CustomerPortal


class CcTextileOrderNowPortal(CustomerPortal):

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if 'cc_textile_pending_order_count' in counters:
            sale_order = request.env['sale.order']
            values['cc_textile_pending_order_count'] = (
                sale_order.search_count(self._cc_textile_prepare_pending_orders_domain(
                    request.env.user.partner_id
                ))
                if sale_order.has_access('read')
                else 0
            )
        return values

    def _cc_textile_prepare_pending_orders_domain(self, partner):
        return [
            ('partner_id', 'child_of', [partner.commercial_partner_id.id]),
            ('state', 'in', ('draft', 'sent')),
            ('cc_textile_order_now_requires_approval', '=', True),
            ('cc_textile_order_now_approval_state', '=', 'pending'),
        ]

    @http.route(
        ['/my/pending-orders', '/my/pending-orders/page/<int:page>'],
        type='http',
        auth='user',
        website=True,
    )
    def portal_my_cc_textile_pending_orders(self, page=1, **kwargs):
        sale_order = request.env['sale.order']
        domain = self._cc_textile_prepare_pending_orders_domain(request.env.user.partner_id)
        order_count = sale_order.search_count(domain)
        pager = portal_pager(
            url='/my/pending-orders',
            total=order_count,
            page=page,
            step=self._items_per_page,
        )
        orders = sale_order.search(
            domain,
            order='date_order desc',
            limit=self._items_per_page,
            offset=pager['offset'],
        )
        return request.render('cc_textile_website_order_now.portal_my_pending_orders', {
            'orders': orders,
            'page_name': 'cc_textile_pending_orders',
            'pager': pager,
            'default_url': '/my/pending-orders',
        })
