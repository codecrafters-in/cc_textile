from odoo.http import request, route

from odoo.addons.website_sale.controllers.main import WebsiteSale


class WebsiteSaleProductTracking(WebsiteSale):
    MAX_TIME_SPENT_SECONDS = 5 * 60

    @route("/shop/products/recently_viewed_update", type="jsonrpc", auth="public", website=True)
    def products_recently_viewed_update(
        self,
        product_id,
        time_spent_seconds=0,
        cc_textile_open_count=0,
        **kwargs
    ):
        time_spent_hours = self._get_time_spent_hours(time_spent_seconds)
        open_count = self._get_open_count(cc_textile_open_count)
        if not time_spent_hours or open_count:
            result = super().products_recently_viewed_update(product_id, **kwargs)
        else:
            result = {}
        if time_spent_hours or open_count:
            self._add_product_engagement(product_id, time_spent_hours, open_count)
        return result

    def _get_time_spent_hours(self, time_spent_seconds):
        try:
            seconds = int(float(time_spent_seconds or 0))
        except (TypeError, ValueError):
            return 0.0
        if seconds <= 0:
            return 0.0
        return min(seconds, self.MAX_TIME_SPENT_SECONDS) / 3600.0

    def _get_open_count(self, open_count):
        try:
            return min(max(int(open_count or 0), 0), 1)
        except (TypeError, ValueError):
            return 0

    def _add_product_engagement(self, product_id, time_spent_hours=0.0, open_count=0):
        try:
            product_id = int(product_id)
        except (TypeError, ValueError):
            return

        visitor_sudo = request.env["website.visitor"]._get_visitor_from_request(force_create=True)
        if not visitor_sudo:
            return

        track_sudo = request.env["website.track"].sudo().search([
            ("visitor_id", "=", visitor_sudo.id),
            ("product_id", "=", product_id),
        ], order="visit_datetime desc, id desc", limit=1)
        if track_sudo:
            track_sudo.write({
                "cc_textile_time_spent_hours": (
                    track_sudo.cc_textile_time_spent_hours + time_spent_hours
                ),
                "cc_textile_open_count": track_sudo.cc_textile_open_count + open_count,
            })
