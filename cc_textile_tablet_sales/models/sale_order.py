from collections import defaultdict
from datetime import datetime, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.tools import format_amount


class SaleOrder(models.Model):
    _inherit = "sale.order"

    cc_textile_transport_id = fields.Many2one(
        "res.partner",
        string="Transport Partner",
        domain="[('is_transport', '=', True)]",
        copy=False,
    )
    cc_textile_tablet_notes = fields.Text(string="Tablet Notes")

    @api.model
    def _cc_textile_tablet_category_tree(self):
        """All product categories as a 2-level tree for the filter chips.

        Every category is shown (empty ones included). Only the Odoo root
        category ("All") is hidden, and its direct children are re-based to the
        top level — so the main groups (Bottom, Kurti, Sets, Dupatta, Goods, …)
        appear as top-level chips and their sub-categories (Jeans, Cotton, …)
        are returned with parent_id pointing at them for drill-down filtering.
        """
        root = self.env.ref("product.product_category_all", raise_if_not_found=False)
        root_id = root.id if root else False
        categories = self.env["product.category"].search(
            [], order="parent_path, name", limit=300
        )
        result = []
        for category in categories:
            if root_id and category.id == root_id:
                continue
            parent = category.parent_id
            effective_parent = parent.id if (parent and parent.id != root_id) else False
            result.append({
                "id": category.id,
                "name": category.name,
                "short_name": category.name,
                "parent_id": effective_parent,
            })
        return result

    @api.model
    def cc_textile_tablet_bootstrap(self):
        customer_types = self.env["cc.textile.customer.type"].search([("active", "=", True)])
        categories = self._cc_textile_tablet_category_tree()
        website = self._cc_textile_tablet_default_website()
        return {
            "user": {
                "name": self.env.user.name,
                "company": self.env.company.display_name,
            },
            "currency": self._cc_textile_tablet_currency_payload(self.env.company.currency_id),
            "customer_types": [
                {
                    "id": customer_type.id,
                    "name": customer_type.display_name,
                    "pricelist": customer_type.pricelist_id.display_name if customer_type.pricelist_id else "",
                }
                for customer_type in customer_types
            ],
            "categories": categories,
            "website": {
                "id": website.id,
                "name": website.display_name if website else "",
                "warehouse": website.warehouse_id.display_name if website and website.warehouse_id else "",
            },
            "whatsapp_available": self._cc_textile_tablet_whatsapp_available(),
            "payment_terms": [
                {"id": pt.id, "name": pt.name}
                for pt in self.env["account.payment.term"].search(
                    [("active", "=", True)], order="name", limit=50
                )
            ],
        }

    @api.model
    def cc_textile_tablet_search_customers(self, query="", limit=12):
        domain = Domain("customer_rank", ">", 0) & Domain("active", "=", True)
        query = (query or "").strip()
        if query:
            search_fields = ["name", "phone", "vat"]
            if "mobile" in self.env["res.partner"]._fields:
                search_fields.append("mobile")
            search_domain = Domain.OR([
                Domain(field_name, "ilike", query)
                for field_name in search_fields
            ])
            domain &= search_domain
        partners = self.env["res.partner"].search(domain, order="write_date desc, name", limit=limit)
        return [self._cc_textile_tablet_partner_payload(partner) for partner in partners]

    @api.model
    def cc_textile_tablet_create_customer(self, values):
        values = values or {}
        name = (values.get("name") or "").strip()
        if not name:
            raise ValidationError(_("Customer name is required."))

        customer_type = self.env["cc.textile.customer.type"].browse(
            int(values.get("customer_type_id") or 0)
        ).exists()
        partner_values = {
            "name": name,
            "company_type": "company",
            "customer_rank": 1,
            "phone": (values.get("phone") or "").strip(),
            "vat": (values.get("vat") or "").strip(),
            "street": (values.get("street") or "").strip(),
            "cc_textile_customer_type_id": customer_type.id,
            "cc_textile_details_submitted": True,
            "cc_textile_approval_state": "approved",
        }
        phone_value = (values.get("mobile") or values.get("phone") or "").strip()
        if "mobile" in self.env["res.partner"]._fields:
            partner_values["mobile"] = phone_value
        elif phone_value:
            partner_values["phone"] = phone_value
        if customer_type.pricelist_id:
            partner_values["property_product_pricelist"] = customer_type.pricelist_id.id
        partner = self.env["res.partner"].create(partner_values)
        return self._cc_textile_tablet_partner_payload(partner)

    @api.model
    def cc_textile_tablet_create_order(self, partner_id):
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(_("Select a customer before creating an order."))

        order = self.create(self._cc_textile_tablet_order_values(partner))
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_start_order(self, partner_id):
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(_("Select a customer before creating an order."))
        return self._cc_textile_tablet_draft_payload(partner, [])

    @api.model
    def cc_textile_tablet_preview_order(self, partner_id, lines=None, discount_type=False, value=0.0):
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(_("Select a customer before updating the order."))
        return self._cc_textile_tablet_draft_payload(partner, lines or [], discount_type, value)

    def _cc_textile_tablet_order_values(self, partner):
        website = self._cc_textile_tablet_default_website()
        pricelist = self._cc_textile_tablet_partner_pricelist(partner)
        order_values = {
            "partner_id": partner.id,
            "origin": _("Tablet Sales"),
            "user_id": self.env.user.id,
        }
        if website:
            order_values["website_id"] = website.id
            if website.warehouse_id:
                order_values["warehouse_id"] = website.warehouse_id.id
        if pricelist:
            order_values["pricelist_id"] = pricelist.id

        return order_values

    @api.model
    def cc_textile_tablet_get_order(self, order_id):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The tablet sales order was not found."))
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_search_products(self, order_id, query="", category_id=False, limit=30, price_min=False, price_max=False):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("Create or select an order before adding products."))

        domain = self._cc_textile_tablet_product_domain(order)
        if category_id:
            domain &= Domain("categ_id", "child_of", int(category_id))
        query = (query or "").strip()
        if query:
            domain &= Domain.OR([
                Domain("name", "ilike", query),
                Domain("default_code", "ilike", query),
                Domain("barcode", "ilike", query),
            ])

        fetch_limit = min(int(limit) * 5, 200)
        products = self.env["product.product"].search(domain, order="name, default_code", limit=fetch_limit)
        prices = order._cc_textile_tablet_prices(products)
        if price_min is not False:
            products = products.filtered(lambda p: prices.get(p.id, 0) >= float(price_min))
        if price_max is not False:
            products = products.filtered(lambda p: prices.get(p.id, 0) <= float(price_max))
        return order._cc_textile_tablet_group_by_template(products, prices)[:limit]

    @api.model
    def cc_textile_tablet_search_products_for_partner(
        self, partner_id, lines=None, query="", category_id=False, limit=30, price_min=False, price_max=False
    ):
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(_("Select a customer before adding products."))

        order = self._cc_textile_tablet_virtual_order(partner)
        domain = self._cc_textile_tablet_product_domain(order)
        if category_id:
            domain &= Domain("categ_id", "child_of", int(category_id))
        query = (query or "").strip()
        if query:
            domain &= Domain.OR([
                Domain("name", "ilike", query),
                Domain("default_code", "ilike", query),
                Domain("barcode", "ilike", query),
            ])

        fetch_limit = min(int(limit) * 5, 200)
        products = self.env["product.product"].search(domain, order="name, default_code", limit=fetch_limit)
        prices = order._cc_textile_tablet_prices(products)
        if price_min is not False:
            products = products.filtered(lambda p: prices.get(p.id, 0) >= float(price_min))
        if price_max is not False:
            products = products.filtered(lambda p: prices.get(p.id, 0) <= float(price_max))
        cart_quantities = order._cc_textile_tablet_cart_quantities(lines or [])
        return order._cc_textile_tablet_group_by_template(products, prices, cart_quantities)[:limit]

    @api.model
    def cc_textile_tablet_get_price_range(self, partner_id, category_id=False):
        from math import ceil, floor
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            return {"min_price": 0, "max_price": 0}
        order = self._cc_textile_tablet_virtual_order(partner)
        domain = self._cc_textile_tablet_product_domain(order)
        if category_id:
            domain &= Domain("categ_id", "child_of", int(category_id))
        products = self.env["product.product"].search(domain, limit=500)
        prices = order._cc_textile_tablet_prices(products)
        values = [v for v in prices.values() if v and v > 0]
        if not values:
            return {"min_price": 0, "max_price": 0}
        return {"min_price": floor(min(values)), "max_price": ceil(max(values))}

    @api.model
    def cc_textile_tablet_search_orders(self, query="", status_filter=False, limit=25, offset=0):
        base_domain = Domain("id", "!=", 0)  # no origin filter — show all accessible orders
        query = (query or "").strip()
        if query:
            base_domain &= Domain.OR([
                Domain("name", "ilike", query),
                Domain("partner_id.name", "ilike", query),
            ])
        if status_filter == "pending":
            base_domain &= Domain("state", "in", ["draft", "sent"])
        elif status_filter == "confirmed":
            base_domain &= Domain("state", "in", ["sale", "done"])
        elif status_filter == "cancel":
            base_domain &= Domain("state", "=", "cancel")
        limit = int(limit)
        offset = int(offset)
        # Fetch one extra to know if more pages exist
        orders = self.search(base_domain, order="date_order desc", limit=limit + 1, offset=offset)
        has_more = len(orders) > limit
        visible_orders = orders[:limit]
        return {
            "orders": [
                self._cc_textile_tablet_order_summary(order)
                for order in visible_orders
            ],
            "has_more": has_more,
            "offset": offset,
        }

    def _cc_textile_tablet_order_summary(self, order):
        return {
            "id": order.id,
            "name": order.name,
            "date_order": fields.Datetime.to_string(order.date_order),
            "partner_id": order.partner_id.id,
            "partner_name": order.partner_id.name,
            "amount_total": order.amount_total,
            "amount_total_display": format_amount(self.env, order.amount_total, order.currency_id),
            "state": order.state,
            "state_label": dict(self._fields["state"].selection).get(order.state, order.state),
            "approval_state": order.cc_textile_order_now_approval_state or False,
            "requires_approval": order.cc_textile_order_now_requires_approval,
            "line_count": len(order.order_line.filtered(
                lambda l: not l.display_type and not l._is_global_discount()
            )),
            "can_edit": order.state not in ("cancel", "done"),
        }

    @api.model
    def cc_textile_tablet_get_order_kpis(self):
        return {
            "total": self.search_count([]),
            "pending": self.search_count([("state", "in", ["draft", "sent"])]),
            "confirmed": self.search_count([("state", "in", ["sale", "done"])]),
            "cancel": self.search_count([("state", "=", "cancel")]),
        }

    # Number of variants under the low-stock threshold counted on the dashboard.
    _CC_TABLET_LOW_STOCK_THRESHOLD = 10

    @api.model
    def cc_textile_tablet_dashboard(self, period="today"):
        """Single-call payload for the tablet home screen.

        Returns sales for the selected period (today/week/month) with a trend
        vs. the previous comparable window, an attention strip (approvals,
        quotations, low stock, new customers), KPI tiles, a 7-day sales trend,
        and top categories/products/customers plus recent orders and activity.
        Everything is computed with plain ``search`` so it stays portable across
        Odoo versions (no read_group/pytz dependency).
        """
        period = period if period in ("today", "week", "month") else "today"
        currency = self.env.company.currency_id
        money = lambda value: format_amount(self.env, value or 0.0, currency)

        now_utc = fields.Datetime.now()
        now_local = fields.Datetime.context_timestamp(self, now_utc)
        offset = now_local.utcoffset() or timedelta(0)

        def local_midnight_utc(days_back=0):
            day = (now_local - timedelta(days=days_back)).date()
            return datetime(day.year, day.month, day.day) - offset

        end_utc = now_utc + timedelta(seconds=1)
        if period == "today":
            cur_start = local_midnight_utc(0)
            prev_start = local_midnight_utc(1)
        elif period == "week":
            cur_start = now_utc - timedelta(days=7)
            prev_start = now_utc - timedelta(days=14)
        else:  # month
            cur_start = now_utc - timedelta(days=30)
            prev_start = now_utc - timedelta(days=60)
        prev_end = cur_start

        # One query covers the period, the previous window and the 7-day trend.
        window_start = min(prev_start, local_midnight_utc(6))
        window_orders = self.search([
            ("date_order", ">=", window_start),
            ("state", "!=", "cancel"),
        ])

        def total_in(orders, start, end):
            amount, count = 0.0, 0
            for order in orders:
                if order.date_order and start <= order.date_order < end:
                    amount += order.amount_total
                    count += 1
            return amount, count

        cur_amount, cur_count = total_in(window_orders, cur_start, end_utc)
        prev_amount, _prev_count = total_in(window_orders, prev_start, prev_end)
        trend_pct = (
            round((cur_amount - prev_amount) / prev_amount * 100.0, 1)
            if prev_amount
            else None
        )
        avg_order = (cur_amount / cur_count) if cur_count else 0.0

        trend = []
        for index in range(6, -1, -1):
            day_start = local_midnight_utc(index)
            day_end = local_midnight_utc(index - 1) if index > 0 else end_utc
            day_amount, _day_count = total_in(window_orders, day_start, day_end)
            label = now_local - timedelta(days=index)
            trend.append({
                "label": label.strftime("%a"),
                "date": label.strftime("%Y-%m-%d"),
                "amount": day_amount,
            })

        period_orders = window_orders.filtered(
            lambda order: order.date_order and order.date_order >= cur_start
        )

        # Top customers (by spend in the selected period).
        customer_totals = defaultdict(float)
        for order in period_orders:
            if order.partner_id:
                customer_totals[order.partner_id.id] += order.amount_total
        top_customers = []
        for partner_id, amount in sorted(
            customer_totals.items(), key=lambda kv: kv[1], reverse=True
        )[:5]:
            partner = self.env["res.partner"].browse(partner_id)
            top_customers.append({
                "id": partner_id,
                "name": partner.display_name,
                "amount": amount,
                "amount_display": money(amount),
            })

        # Top products & categories from the period's order lines.
        product_qty = defaultdict(float)
        product_amount = defaultdict(float)
        category_amount = defaultdict(float)
        category_name = {}
        for line in period_orders.order_line:
            if line.display_type or not line.product_id or line._is_global_discount():
                continue
            product = line.product_id
            product_qty[product.id] += line.product_uom_qty
            product_amount[product.id] += line.price_subtotal
            category = product.categ_id
            if category:
                category_amount[category.id] += line.price_subtotal
                category_name[category.id] = category.name
        top_products = []
        for product_id, amount in sorted(
            product_amount.items(), key=lambda kv: kv[1], reverse=True
        )[:5]:
            product = self.env["product.product"].browse(product_id)
            top_products.append({
                "id": product_id,
                "template_id": product.product_tmpl_id.id,
                "name": product.with_context(display_default_code=False).display_name,
                "qty": product_qty[product_id],
                "uom": product.uom_id.name,
                "amount": amount,
                "amount_display": money(amount),
                "image_url": product._cc_textile_tablet_image_url(),
            })
        total_category_amount = sum(category_amount.values()) or 0.0
        top_categories = []
        for category_id, amount in sorted(
            category_amount.items(), key=lambda kv: kv[1], reverse=True
        )[:6]:
            top_categories.append({
                "id": category_id,
                "name": category_name.get(category_id, ""),
                "amount": amount,
                "amount_display": money(amount),
                "pct": round(amount / total_category_amount * 100.0) if total_category_amount else 0,
            })

        # Stock value on hand + low-stock variants.
        low_threshold = self._CC_TABLET_LOW_STOCK_THRESHOLD
        products = self.env["product.product"].search([
            ("active", "=", True),
            ("sale_ok", "=", True),
            ("is_storable", "=", True),
            ("type", "!=", "combo"),
            ("product_tmpl_id.cc_textile_set_option_id", "=", False),
        ], limit=3000)
        products.mapped("free_qty")
        products.mapped("qty_available")
        stock_value = 0.0
        low_products = []
        low_count = 0
        for product in products:
            stock_value += (product.qty_available or 0.0) * (product.standard_price or 0.0)
            if product.free_qty <= low_threshold:
                low_count += 1
                low_products.append(product)
        low_products = sorted(low_products, key=lambda product: product.free_qty)[:8]
        low_stock = [{
            "id": product.id,
            "template_id": product.product_tmpl_id.id,
            "name": product.with_context(display_default_code=False).display_name,
            "free_qty": product.free_qty,
            "image_url": product._cc_textile_tablet_image_url(),
        } for product in low_products]

        # Attention strip.
        approvals = 0
        if "cc_textile_order_now_approval_state" in self._fields:
            approvals = self.search_count([
                ("cc_textile_order_now_approval_state", "=", "pending"),
            ])
        quotations = self.search_count([("state", "in", ["draft", "sent"])])
        new_customers = self.env["res.partner"].search_count([
            ("customer_rank", ">", 0),
            ("create_date", ">=", cur_start),
        ])

        # KPI tiles.
        today_start = local_midnight_utc(0)
        orders_today = self.search_count([
            ("date_order", ">=", today_start),
            ("state", "!=", "cancel"),
        ])
        confirmed = self.search_count([("state", "in", ["sale", "done"])])
        customers = self.env["res.partner"].search_count([("customer_rank", ">", 0)])
        transfers_ready = self.env["stock.picking"].search_count([
            ("picking_type_code", "=", "internal"),
            ("company_id", "=", self.env.company.id),
            ("state", "in", ["assigned", "confirmed"]),
        ])
        inward_model = self.env["cc.textile.manual.inward"]
        inward_today = inward_model.search([("date", ">=", today_start)])
        inward_today_qty = sum(inward_today.mapped("total_quantity"))

        # Recent orders + recent activity feed (inward & transfers merged).
        recent_orders = [
            self._cc_textile_tablet_order_summary(order)
            for order in self.search([], order="date_order desc", limit=5)
        ]
        activity = []
        for entry in inward_model.search([], order="date desc", limit=4):
            activity.append({
                "type": "inward",
                "id": entry.id,
                "name": entry.name or _("Inward"),
                "qty": entry.total_quantity,
                "state": entry.state,
                "date": fields.Datetime.to_string(entry.date),
            })
        for picking in self.env["stock.picking"].search([
            ("picking_type_code", "=", "internal"),
            ("company_id", "=", self.env.company.id),
        ], order="id desc", limit=4):
            activity.append({
                "type": "transfer",
                "id": picking.id,
                "name": picking.name,
                "qty": sum(picking.move_ids.mapped("product_uom_qty")),
                "state": picking.state,
                "src": picking.location_id.display_name,
                "dest": picking.location_dest_id.display_name,
                "date": fields.Datetime.to_string(picking.scheduled_date or picking.create_date),
            })
        activity = sorted(activity, key=lambda item: item["date"] or "", reverse=True)[:6]

        return {
            "period": period,
            "user_name": self.env.user.name,
            "currency": self._cc_textile_tablet_currency_payload(currency),
            "sales": {
                "amount": cur_amount,
                "amount_display": money(cur_amount),
                "order_count": cur_count,
                "avg_order": avg_order,
                "avg_order_display": money(avg_order),
                "trend_pct": trend_pct,
            },
            "attention": {
                "approvals": approvals,
                "quotations": quotations,
                "low_stock": low_count,
                "new_customers": new_customers,
            },
            "metrics": {
                "orders_today": orders_today,
                "confirmed": confirmed,
                "customers": customers,
                "stock_value": stock_value,
                "stock_value_display": money(stock_value),
                "transfers_ready": transfers_ready,
                "inward_today_count": len(inward_today),
                "inward_today_qty": inward_today_qty,
            },
            "trend": trend,
            "top_categories": top_categories,
            "top_products": top_products,
            "top_customers": top_customers,
            "low_stock": low_stock,
            "recent_orders": recent_orders,
            "recent_activity": activity,
        }

    @api.model
    def cc_textile_tablet_copy_order(self, order_id, partner_id=False):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("Order not found."))

        # Determine target partner
        if partner_id:
            partner = self.env["res.partner"].browse(partner_id).exists() or order.partner_id
        else:
            partner = order.partner_id

        # Create a fresh order rather than calling order.copy().
        # order.copy() fails on combo products because sale.order.line.linked_line_id
        # has copy=False — child lines are copied with combo_item_id set but no
        # linked_line_id, which trips the _check_combo_item_id constraint.
        new_order = self.create(self._cc_textile_tablet_order_values(partner))

        # Rebuild lines in sequence — skip combo child lines (they are created by
        # _cc_textile_tablet_add_combo_product together with the parent line).
        visible_lines = order.order_line.filtered(
            lambda l: not l.display_type and not l.combo_item_id and not l._is_global_discount()
        ).sorted("sequence")

        for line in visible_lines:
            if line.product_type == "combo":
                combo_child = line.linked_line_ids.filtered("combo_item_id")[:1]
                if combo_child and combo_child.combo_item_id:
                    new_order._cc_textile_tablet_add_combo_product(
                        line.product_id, combo_child.combo_item_id, line.product_uom_qty
                    )
                else:
                    new_order._cc_textile_tablet_add_regular_product(line.product_id, line.product_uom_qty)
            else:
                new_order._cc_textile_tablet_add_regular_product(line.product_id, line.product_uom_qty)

        return new_order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_reset_to_draft(self, order_id):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("Order not found."))
        if order.state != "cancel":
            raise UserError(_("Only cancelled orders can be reset to draft."))
        order.action_draft()
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_cancel_order(self, order_id):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("Order not found."))
        if order.state not in ("cancel", "done"):
            order.action_cancel()
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_add_product_to_order(self, order_id, product_id, quantity, combo_item_id=False):
        order = self.browse(order_id).exists()
        if not order or order.state in ("cancel", "done"):
            raise UserError(_("Cannot add products to this order."))
        product = self.env["product.product"].browse(product_id).exists()
        if not product:
            raise UserError(_("Product not found."))
        if product.type == "combo":
            combo_item = self.env["product.combo.item"].browse(combo_item_id or 0).exists()
            order._cc_textile_tablet_add_combo_product(product, combo_item, quantity)
        else:
            order._cc_textile_tablet_add_regular_product(product, quantity)
        if order.cc_textile_order_now_requires_approval:
            pending_pickings = order.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
            if pending_pickings:
                warehouse = order.cc_textile_order_now_stock_warehouse_id or order.warehouse_id
                existing_product_ids = pending_pickings.move_ids.mapped("product_id").ids
                new_lines = order._cc_textile_order_now_stock_lines()
                for line in new_lines.filtered(lambda l: l.product_id.id not in existing_product_ids):
                    pending_pickings[0].write({"move_ids": [(0, 0, {
                        "description_picking": line.product_id.display_name,
                        "product_id": line.product_id.id,
                        "product_uom_qty": line.product_uom_qty,
                        "product_uom": line.product_uom_id.id,
                        "location_id": warehouse.lot_stock_id.id,
                        "location_dest_id": order.partner_shipping_id.property_stock_customer.id,
                        "sale_line_id": line.id,
                        "company_id": warehouse.company_id.id,
                        "picking_type_id": warehouse.out_type_id.id,
                    })]})
                pending_pickings.action_assign()
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_scan_barcode(self, order_id, barcode):
        order = self.browse(order_id).exists()
        barcode = (barcode or "").strip()
        if not order or not barcode:
            raise UserError(_("Scan or enter a barcode first."))
        products = self.env["product.product"].search(
            Domain.AND([
                self._cc_textile_tablet_product_domain(order),
                Domain("barcode", "=", barcode),
            ]),
            limit=2,
        )
        if not products:
            raise UserError(_("No sellable product was found for barcode %s.", barcode))
        if len(products) > 1:
            raise UserError(_("More than one product uses barcode %s.", barcode))
        prices = order._cc_textile_tablet_prices(products)
        return order._cc_textile_tablet_product_payload(products, prices)

    @api.model
    def cc_textile_tablet_scan_barcode_for_partner(self, partner_id, lines=None, barcode=""):
        partner = self.env["res.partner"].browse(partner_id).exists()
        barcode = (barcode or "").strip()
        if not partner or not barcode:
            raise UserError(_("Scan or enter a barcode first."))

        order = self._cc_textile_tablet_virtual_order(partner)
        products = self.env["product.product"].search(
            Domain.AND([
                self._cc_textile_tablet_product_domain(order),
                Domain("barcode", "=", barcode),
            ]),
            limit=2,
        )
        if not products:
            raise UserError(_("No sellable product was found for barcode %s.", barcode))
        if len(products) > 1:
            raise UserError(_("More than one product uses barcode %s.", barcode))
        prices = order._cc_textile_tablet_prices(products)
        cart_quantities = order._cc_textile_tablet_cart_quantities(lines or [])
        return order._cc_textile_tablet_product_payload(products, prices, cart_quantities)

    @api.model
    def cc_textile_tablet_get_template_variant_data(self, partner_id, product_tmpl_id, lines=None):
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(_("Select a customer before loading variant options."))

        order = self._cc_textile_tablet_virtual_order(partner)
        template = self.env["product.template"].browse(int(product_tmpl_id or 0)).exists()
        if not template:
            raise UserError(_("Product not found."))

        domain = self._cc_textile_tablet_product_domain(order) & Domain("product_tmpl_id", "=", template.id)
        variants = self.env["product.product"].search(domain, order="name")
        if not variants:
            raise UserError(_("No variants are available for this product."))

        prices = order._cc_textile_tablet_prices(variants)
        cart_quantities = order._cc_textile_tablet_cart_quantities(lines or [])

        all_ptavs = variants.mapped("product_template_attribute_value_ids")
        attribute_records = all_ptavs.mapped("attribute_id").sorted(lambda a: (a.sequence, a.id))

        attributes = []
        for attribute in attribute_records:
            attr_ptavs = all_ptavs.filtered(
                lambda ptav: ptav.attribute_id == attribute
            ).sorted(lambda ptav: (ptav.product_attribute_value_id.sequence, ptav.id))

            values = []
            for ptav in attr_ptavs:
                is_available = any(
                    order._cc_textile_tablet_stock_payload(v, cart_quantities)["is_available"]
                    for v in variants
                    if ptav in v.product_template_attribute_value_ids
                )
                values.append({
                    "id": ptav.id,
                    "value_id": ptav.product_attribute_value_id.id,
                    "name": ptav.name,
                    "html_color": ptav.product_attribute_value_id.html_color or False,
                    "is_available": is_available,
                })

            if values:
                attributes.append({
                    "id": attribute.id,
                    "name": attribute.name,
                    "display_type": attribute.display_type,
                    "values": values,
                })

        variant_payloads = []
        for variant in variants:
            stock = order._cc_textile_tablet_stock_payload(variant, cart_quantities)
            price = prices.get(variant.id, variant.lst_price)
            # Key by product.attribute.value id (not the template attribute value
            # id) so it matches the value_id the tablet filters on. Keying by
            # ptav.id only worked when the two ids happened to coincide, which
            # broke variant filtering for most templates.
            key = {
                str(ptav.attribute_id.id): ptav.product_attribute_value_id.id
                for ptav in variant.product_template_attribute_value_ids
            }
            variant_name = " / ".join(
                f"{ptav.attribute_id.name}: {ptav.name}"
                for ptav in variant.product_template_attribute_value_ids.sorted(
                    lambda ptav: (ptav.attribute_id.sequence, ptav.attribute_id.id)
                )
            ) or variant.with_context(display_default_code=False).display_name
            variant_payloads.append({
                "id": variant.id,
                "name": variant_name,
                "key": key,
                "price": price,
                "price_display": format_amount(self.env, price, order.currency_id),
                "image_url": variant._cc_textile_tablet_image_url(),
                "default_code": variant.default_code or "",
                "barcode": variant.barcode or "",
                **stock,
            })

        return {
            "template_id": template.id,
            "template_name": template.with_context(display_default_code=False).name,
            "attributes": attributes,
            "variants": variant_payloads,
        }

    @api.model
    def cc_textile_tablet_get_set_selector_data(self, partner_id, product_id, lines=None):
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(_("Select a customer before choosing set options."))

        order = self._cc_textile_tablet_virtual_order(partner)
        product = self.env["product.product"].browse(int(product_id or 0)).exists()
        if not product or product.type != "combo":
            raise UserError(_("Select a set product first."))

        textile_set = product.product_tmpl_id.cc_textile_set_id
        if not textile_set:
            raise UserError(_("This product is not a textile set."))

        data = textile_set.with_context(
            cc_textile_tablet_pricelist_id=order.pricelist_id.id or False,
        )._cc_textile_get_website_selector_data()
        parent_price = order._cc_textile_tablet_price(product)
        cart_quantities = order._cc_textile_tablet_cart_quantities(lines or [])

        # Lookup of attribute / value names so each option can be labelled
        # "color: Red / size: L" like the variant selector, instead of showing
        # a blank or the raw kit product name.
        attr_lookup = {
            attribute["id"]: {
                "name": attribute["name"],
                "values": {value["id"]: value["name"] for value in attribute["values"]},
            }
            for attribute in data.get("attributes", [])
        }

        for option in data["options"]:
            extra_price = option.get("extra_price", 0.0)
            final_price = parent_price + extra_price
            option["final_price"] = final_price
            option["base_price"] = parent_price
            option["final_price_display"] = format_amount(self.env, final_price, order.currency_id)

            name_parts = []
            for attribute_id, value_id in (option.get("key") or {}).items():
                attribute = attr_lookup.get(int(attribute_id))
                if not attribute:
                    continue
                value_name = attribute["values"].get(value_id)
                if value_name:
                    name_parts.append("%s: %s" % (attribute["name"], value_name))
            composed_name = " / ".join(name_parts)
            if composed_name:
                option["name"] = composed_name

            option_product = self.env["product.product"].browse(option["product_id"]).exists()
            if option_product:
                stock = order._cc_textile_tablet_stock_payload(option_product, cart_quantities)
                option["available_qty"] = stock["available_qty"]
                option["is_available"] = stock["is_available"]
                option["free_qty"] = stock["free_qty"]

        return data

    @api.model
    def cc_textile_tablet_get_combo_options(self, order_id, product_id):
        order = self.browse(order_id).exists()
        product = self.env["product.product"].browse(product_id).exists()
        if not order or not product or product.type != "combo":
            return []
        return order._cc_textile_tablet_combo_options_payload(product_id)

    @api.model
    def cc_textile_tablet_get_combo_options_for_partner(self, partner_id, product_id, lines=None):
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(_("Select a customer before choosing set options."))
        order = self._cc_textile_tablet_virtual_order(partner)
        return order._cc_textile_tablet_combo_options_payload(product_id, lines or [])

    @api.model
    def cc_textile_tablet_add_product(self, order_id, product_id, quantity=1.0, combo_item_id=False):
        order = self.browse(order_id).exists()
        product = self.env["product.product"].browse(product_id).exists()
        quantity = float(quantity or 1.0)
        if not order or not product:
            raise UserError(_("Select a product before adding it to the order."))
        if quantity <= 0:
            raise ValidationError(_("Quantity must be greater than zero."))

        if product.type == "combo":
            combo_item = self.env["product.combo.item"].browse(int(combo_item_id or 0)).exists()
            if not combo_item:
                raise UserError(_("Select a set option before adding this set."))
            if combo_item not in product.product_tmpl_id.combo_ids.combo_item_ids:
                raise UserError(_("The selected set option does not belong to this product."))
            order._cc_textile_tablet_add_combo_product(product, combo_item, quantity)
        else:
            order._cc_textile_tablet_add_regular_product(product, quantity)

        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_confirm_order_from_tablet(
        self, partner_id, lines=None, logistics=None, notes_data=None
    ):
        partner = self.env["res.partner"].browse(partner_id).exists()
        if not partner:
            raise UserError(_("Select a customer before confirming the order."))
        preview_order = self._cc_textile_tablet_virtual_order(partner)
        normalized_lines = preview_order._cc_textile_tablet_normalize_draft_lines(partner, lines or [])
        if not normalized_lines:
            raise UserError(_("Add at least one product before confirming the order."))

        order = self.create(self._cc_textile_tablet_order_values(partner))
        for line_data in normalized_lines:
            product = self.env["product.product"].browse(line_data["product_id"]).exists()
            quantity = line_data["quantity"]
            if product.type == "combo":
                combo_item = self.env["product.combo.item"].browse(
                    line_data.get("combo_item_id") or 0
                ).exists()
                values = order._cc_textile_tablet_add_combo_product(product, combo_item, quantity)
            else:
                values = order._cc_textile_tablet_add_regular_product(product, quantity)
            visible_line = order.order_line.filtered(lambda order_line: order_line.id == values.get("line_id"))
            if not visible_line:
                continue
            price_line = visible_line._cc_textile_tablet_price_line()
            if price_line:
                price_line.write({"price_unit": line_data.get("order_price_unit", line_data["price_unit"])})
            (visible_line | visible_line.linked_line_ids.filtered("combo_item_id")).write({
                "discount": line_data["discount"],
            })

        if logistics:
            self._cc_textile_tablet_apply_logistics(order, logistics)
        if notes_data:
            self._cc_textile_tablet_apply_notes(order, notes_data)
        self._cc_textile_tablet_ensure_warehouse(order)
        order._cc_textile_mark_order_now_pending(source="tablet")
        return order._cc_textile_tablet_payload()

    def _cc_textile_tablet_apply_logistics(self, order, logistics):
        vals = {}
        transport_id = int(logistics.get("transport_id") or 0)
        if transport_id:
            vals["cc_textile_transport_id"] = transport_id
        agent_id = int(logistics.get("agent_id") or 0)
        if agent_id and not self.env["cc.textile.agent"].browse(agent_id).exists():
            agent_id = 0
        if agent_id:
            vals["cc_textile_agent_id"] = agent_id
        if logistics.get("delivery_date"):
            try:
                vals["commitment_date"] = fields.Datetime.from_string(logistics["delivery_date"])
            except (ValueError, TypeError):
                pass
        payment_term_id = int(logistics.get("payment_term_id") or 0)
        if payment_term_id:
            vals["payment_term_id"] = payment_term_id
        if vals:
            order.write(vals)
        order._cc_textile_remember_logistics_on_partner()

    def _cc_textile_remember_logistics_on_partner(self):
        """Save transport/agent on the customer so the next order prefills them."""
        for order in self:
            commercial = order.partner_id.commercial_partner_id
            if not commercial:
                continue
            partner_vals = {}
            if (
                order.cc_textile_transport_id
                and commercial.cc_textile_last_transport_id != order.cc_textile_transport_id
            ):
                partner_vals["cc_textile_last_transport_id"] = order.cc_textile_transport_id.id
            if (
                order.cc_textile_agent_id
                and commercial.cc_textile_agent_id != order.cc_textile_agent_id
            ):
                partner_vals["cc_textile_agent_id"] = order.cc_textile_agent_id.id
            if partner_vals:
                commercial.write(partner_vals)

    @api.onchange("partner_id")
    def _onchange_partner_id_cc_textile_transport(self):
        for order in self:
            if order.partner_id and not order.cc_textile_transport_id:
                partner = order.partner_id
                order.cc_textile_transport_id = (
                    partner.cc_textile_last_transport_id
                    or partner.commercial_partner_id.cc_textile_last_transport_id
                )

    def action_confirm(self):
        res = super().action_confirm()
        self._cc_textile_remember_logistics_on_partner()
        return res

    def _cc_textile_tablet_apply_notes(self, order, notes_data):
        discount_type = notes_data.get("discount_type", "percent")
        discount_value = float(notes_data.get("discount_value") or 0)
        remarks = str(notes_data.get("remarks") or "").strip()
        parts = []
        if discount_value:
            symbol = order.currency_id.symbol or ""
            if discount_type == "percent":
                parts.append(_("Discount: %(value)s%%", value=discount_value))
            elif order.currency_id.position == "before":
                parts.append(_("Discount: %(symbol)s%(value)s", symbol=symbol, value=discount_value))
            else:
                parts.append(_("Discount: %(value)s %(symbol)s", value=discount_value, symbol=symbol))
        if remarks:
            parts.append(_("Remarks: %(remarks)s", remarks=remarks))
        vals = {"cc_textile_tablet_notes": "\n".join(parts) or False}
        if remarks:
            vals["client_order_ref"] = remarks
        order.write(vals)

    @api.model
    def cc_textile_tablet_save_notes(self, order_id, notes_data):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("Order not found."))
        self._cc_textile_tablet_apply_notes(order, notes_data or {})
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_save_logistics(self, order_id, logistics=None):
        """Apply transport/agent/payment-term/delivery to an existing order.

        Used by the tablet edit flow so the Logistics step can be changed
        without re-confirming the order.
        """
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The tablet sales order was not found."))
        if order.state in ("cancel", "done"):
            raise UserError(_("Cannot edit logistics on this order."))
        if logistics:
            self._cc_textile_tablet_apply_logistics(order, logistics)
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_update_line(self, line_id, quantity=None, price_unit=None, discount=None):
        line = self.env["sale.order.line"].browse(line_id).exists()
        if not line:
            raise UserError(_("The selected order line was not found."))
        order = line.order_id
        visible_line = line.linked_line_id if line.combo_item_id else line

        if quantity is not None:
            quantity = float(quantity or 0.0)
            order.with_context(cc_textile_tablet_no_stock_cap=True)._cart_update_line_quantity(
                visible_line.id, quantity
            )
            if quantity <= 0:
                return order._cc_textile_tablet_payload()

        visible_line = self.env["sale.order.line"].browse(visible_line.id).exists()
        if not visible_line:
            return order._cc_textile_tablet_payload()

        price_line = visible_line._cc_textile_tablet_price_line()
        if price_unit is not None and price_line:
            price_line.write({"price_unit": float(price_unit or 0.0)})
        if discount is not None:
            discount_value = float(discount or 0.0)
            (visible_line | visible_line.linked_line_ids.filtered("combo_item_id")).write({
                "discount": discount_value,
            })
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_remove_line(self, line_id):
        line = self.env["sale.order.line"].browse(line_id).exists()
        if line:
            visible_line = line.linked_line_id if line.combo_item_id else line
            order = visible_line.order_id
            visible_line.unlink()
            return order._cc_textile_tablet_payload()
        return {}

    @api.model
    def cc_textile_tablet_apply_order_discount(self, order_id, discount_type=False, value=0.0):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The tablet sales order was not found."))

        self._cc_textile_tablet_apply_discount_to_order(order, discount_type, value)
        return order._cc_textile_tablet_payload()

    def _cc_textile_tablet_apply_discount_to_order(self, order, discount_type=False, value=0.0):
        order.order_line.filtered(lambda line: line._is_global_discount()).unlink()
        value = float(value or 0.0)
        if not value:
            return
        if discount_type == "amount":
            wizard_values = {
                "sale_order_id": order.id,
                "discount_type": "amount",
                "discount_amount": value,
            }
        else:
            wizard_values = {
                "sale_order_id": order.id,
                "discount_type": "so_discount",
                "discount_percentage": value / 100.0,
            }
        self.env["sale.order.discount"].create(wizard_values).action_apply_discount()

    @api.model
    def cc_textile_tablet_confirm_order(self, order_id, logistics=None):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The tablet sales order was not found."))
        if not order.order_line.filtered(lambda line: not line.display_type and not line._is_global_discount()):
            raise UserError(_("Add at least one product before confirming the order."))
        if order.state not in ("draft", "sent"):
            return order._cc_textile_tablet_payload()
        if logistics:
            self._cc_textile_tablet_apply_logistics(order, logistics)
        self._cc_textile_tablet_ensure_warehouse(order)
        order._cc_textile_mark_order_now_pending(source="tablet")
        return order._cc_textile_tablet_payload()

    @api.model
    def cc_textile_tablet_approve_order(self, order_id):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The tablet sales order was not found."))
        if order.state == "cancel":
            raise UserError(_("Cannot confirm a cancelled order."))
        # Already confirmed — nothing to do
        if order.state in ("sale", "done"):
            return order._cc_textile_tablet_payload()
        self._cc_textile_tablet_ensure_warehouse(order)
        if order.cc_textile_order_now_requires_approval and order.cc_textile_order_now_approval_state == "pending":
            # Approve the pending website order — sudo to bypass Sales Manager group check
            order.sudo().action_cc_textile_approve_order_now()
        else:
            # Normal draft order — confirm directly
            order.with_context(skip_procurement=True).action_confirm()
        return order._cc_textile_tablet_payload()

    def _cc_textile_tablet_ensure_warehouse(self, order):
        if not order.warehouse_id:
            warehouse = self.env["stock.warehouse"].search(
                [("company_id", "=", order.company_id.id)], limit=1
            )
            if warehouse:
                order.write({"warehouse_id": warehouse.id})

    @api.model
    def cc_textile_tablet_open_order(self, order_id):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The tablet sales order was not found."))
        return {
            "type": "ir.actions.act_window",
            "name": order.display_name,
            "res_model": "sale.order",
            "res_id": order.id,
            "views": [(False, "form")],
            "view_mode": "form",
            "target": "current",
            "context": dict(self.env.context),
        }

    @api.model
    def cc_textile_tablet_print_order(self, order_id):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The tablet sales order was not found."))
        return self.env.ref("sale.action_report_saleorder").report_action(order)

    @api.model
    def cc_textile_tablet_whatsapp_action(self, order_id):
        order = self.browse(order_id).exists()
        if not order:
            raise UserError(_("The tablet sales order was not found."))
        if not self._cc_textile_tablet_whatsapp_available():
            raise UserError(_("WhatsApp is not configured. Install and configure WhatsApp Sale first."))
        context = {
            "active_model": "sale.order",
            "active_id": order.id,
            "active_ids": order.ids,
        }
        template = self.env.ref("whatsapp_sale.whatsapp_template_sale_order", raise_if_not_found=False)
        if template:
            context["default_wa_template_id"] = template.id
        return {
            "type": "ir.actions.act_window",
            "name": _("Send WhatsApp"),
            "res_model": "whatsapp.composer",
            "views": [(False, "form")],
            "view_mode": "form",
            "target": "new",
            "context": context,
        }

    def _cc_textile_tablet_payload(self):
        self.ensure_one()
        visible_lines = self.order_line.filtered(
            lambda line: not line.display_type and not line.combo_item_id and not line._is_global_discount()
        )
        discount_lines = self.order_line.filtered(lambda line: line._is_global_discount())
        amount_discount = -sum(discount_lines.mapped("price_subtotal"))
        return {
            "id": self.id,
            "name": self.name,
            "state": self.state,
            "state_label": dict(self._fields["state"].selection).get(self.state, self.state),
            "partner": self._cc_textile_tablet_partner_payload(self.partner_id),
            "currency": self._cc_textile_tablet_currency_payload(self.currency_id),
            "pricelist": self.pricelist_id.display_name,
            "warehouse": self.warehouse_id.display_name if self.warehouse_id else "",
            "lines": [line._cc_textile_tablet_line_payload() for line in visible_lines.sorted("sequence")],
            "discount_lines": [line._cc_textile_tablet_discount_line_payload() for line in discount_lines],
            "amount_untaxed": self.amount_untaxed,
            "amount_tax": self.amount_tax,
            "amount_total": self.amount_total,
            "amount_discount": amount_discount,
            "amount_untaxed_display": format_amount(self.env, self.amount_untaxed, self.currency_id),
            "amount_tax_display": format_amount(self.env, self.amount_tax, self.currency_id),
            "amount_total_display": format_amount(self.env, self.amount_total, self.currency_id),
            "amount_discount_display": format_amount(self.env, amount_discount, self.currency_id),
            "can_edit": self.state not in ("cancel", "done"),
            "approval_state": self.cc_textile_order_now_approval_state or False,
            "requires_approval": self.cc_textile_order_now_requires_approval,
            "transport_id": self.cc_textile_transport_id.id if self.cc_textile_transport_id else False,
            "transport_name": self.cc_textile_transport_id.name if self.cc_textile_transport_id else "",
            "transport_phone": self.cc_textile_transport_id.phone if self.cc_textile_transport_id else "",
            "agent_id": self.cc_textile_agent_id.id if self.cc_textile_agent_id else False,
            "agent_name": self.cc_textile_agent_id.partner_id.name if self.cc_textile_agent_id else "",
            "agent_mobile": (self.cc_textile_agent_id.partner_id.phone or "") if self.cc_textile_agent_id else "",
            "commitment_date": self.commitment_date.strftime("%Y-%m-%d") if self.commitment_date else "",
            "payment_term_id": self.payment_term_id.id if self.payment_term_id else False,
            "client_order_ref": self.client_order_ref or "",
            "whatsapp_available": self._cc_textile_tablet_whatsapp_available(),
            "notes": self.cc_textile_tablet_notes or "",
            "remarks": self.client_order_ref or "",
        }

    @api.model
    def _cc_textile_tablet_virtual_order(self, partner):
        order = self.new(self._cc_textile_tablet_order_values(partner))
        order.partner_id = partner
        order.date_order = order.date_order or fields.Datetime.now()
        order._compute_partner_invoice_id()
        order._compute_partner_shipping_id()
        order._compute_fiscal_position_id()
        order._compute_pricelist_id()
        pricelist = self._cc_textile_tablet_partner_pricelist(partner)
        if pricelist:
            order.pricelist_id = pricelist
        order._compute_currency_id()
        return order

    @api.model
    def _cc_textile_tablet_draft_payload(
        self, partner, raw_lines, discount_type=False, discount_value=0.0
    ):
        order = self._cc_textile_tablet_virtual_order(partner)
        lines = order._cc_textile_tablet_normalize_draft_lines(partner, raw_lines or [])
        amount_untaxed_before_discount = sum(line["subtotal"] for line in lines)
        amount_tax_before_discount = sum(line["tax_amount"] for line in lines)
        discount_amount = order._cc_textile_tablet_draft_discount_amount(
            amount_untaxed_before_discount, discount_type, discount_value
        )
        discount_ratio = (
            min(discount_amount / amount_untaxed_before_discount, 1.0)
            if amount_untaxed_before_discount
            else 0.0
        )
        amount_untaxed = max(amount_untaxed_before_discount - discount_amount, 0.0)
        amount_tax = max(amount_tax_before_discount * (1.0 - discount_ratio), 0.0)
        amount_total = amount_untaxed + amount_tax
        discount_lines = []
        if discount_amount:
            discount_lines.append({
                "id": "draft-discount",
                "name": (
                    _("Order Discount %(percent)s%%", percent=discount_value)
                    if discount_type != "amount"
                    else _("Order Discount")
                ),
                "amount": -discount_amount,
                "amount_display": format_amount(self.env, -discount_amount, order.currency_id),
            })
        return {
            "id": False,
            "name": _("New Order"),
            "state": "draft",
            "state_label": _("Draft"),
            "partner": self._cc_textile_tablet_partner_payload(partner),
            "currency": self._cc_textile_tablet_currency_payload(order.currency_id),
            "pricelist": order.pricelist_id.display_name if order.pricelist_id else "",
            "warehouse": order.warehouse_id.display_name if order.warehouse_id else "",
            "lines": lines,
            "discount_lines": discount_lines,
            "amount_untaxed": amount_untaxed,
            "amount_tax": amount_tax,
            "amount_total": amount_total,
            "amount_discount": discount_amount,
            "amount_untaxed_display": format_amount(self.env, amount_untaxed, order.currency_id),
            "amount_tax_display": format_amount(self.env, amount_tax, order.currency_id),
            "amount_total_display": format_amount(self.env, amount_total, order.currency_id),
            "amount_discount_display": format_amount(self.env, discount_amount, order.currency_id),
            "can_edit": True,
            "whatsapp_available": False,
            "logistics_defaults": self._cc_textile_tablet_logistics_defaults(partner, order),
        }

    @api.model
    def _cc_textile_tablet_logistics_defaults(self, partner, order):
        agent = partner.cc_textile_agent_id or partner.commercial_partner_id.cc_textile_agent_id
        transport = (
            partner.cc_textile_last_transport_id
            or partner.commercial_partner_id.cc_textile_last_transport_id
        )
        return {
            "agent_id": agent.id if agent else False,
            "agent_name": agent.partner_id.name if agent else "",
            "agent_mobile": agent.partner_id.phone or "" if agent else "",
            "transport_id": transport.id if transport else False,
            "transport_name": transport.name if transport else "",
            "transport_phone": transport.phone or "" if transport else "",
            "payment_term_id": order.payment_term_id.id if order.payment_term_id else False,
            "payment_term_name": order.payment_term_id.name if order.payment_term_id else "",
        }

    @api.model
    def cc_textile_tablet_search_transports(self, query="", limit=12):
        domain = Domain("is_transport", "=", True) & Domain("active", "=", True)
        query = (query or "").strip()
        if query:
            domain &= Domain("name", "ilike", query)
        partners = self.env["res.partner"].search(domain, order="name", limit=limit)
        return [
            {
                "id": partner.id,
                "name": partner.display_name,
                "phone": partner.phone or "",
            }
            for partner in partners
        ]

    @api.model
    def cc_textile_tablet_search_agents(self, query="", limit=12):
        domain = Domain("active", "=", True)
        query = (query or "").strip()
        if query:
            domain &= Domain("partner_id.name", "ilike", query)
        agents = self.env["cc.textile.agent"].search(domain, order="partner_id", limit=limit)
        return [
            {
                "id": agent.id,
                "name": agent.partner_id.name,
                "mobile": agent.partner_id.phone or "",
            }
            for agent in agents
        ]

    def _cc_textile_tablet_draft_discount_amount(self, amount_untaxed, discount_type, value):
        value = float(value or 0.0)
        if value <= 0.0 or amount_untaxed <= 0.0:
            return 0.0
        if discount_type == "amount":
            return min(value, amount_untaxed)
        return amount_untaxed * min(value, 100.0) / 100.0

    def _cc_textile_tablet_normalize_draft_lines(self, partner, raw_lines):
        self.ensure_one()
        cart_quantities = self._cc_textile_tablet_cart_quantities(raw_lines)
        rows = []
        for index, raw_line in enumerate(raw_lines):
            product = self.env["product.product"].browse(int(raw_line.get("product_id") or 0)).exists()
            if not product:
                continue
            quantity = float(raw_line.get("quantity") or 0.0)
            if quantity <= 0.0:
                continue
            combo_item = self.env["product.combo.item"]
            price_product = product
            price = self._cc_textile_tablet_price(product, quantity)
            linked_items = []
            if product.type == "combo":
                combo_item = self.env["product.combo.item"].browse(
                    int(raw_line.get("combo_item_id") or 0)
                ).exists()
                if not combo_item:
                    raise UserError(_("Select a set option before adding this set."))
                if combo_item not in product.product_tmpl_id.combo_ids.combo_item_ids:
                    raise UserError(_("The selected set option does not belong to this product."))
                price_product = combo_item.product_id
                price += combo_item.extra_price
                linked_items = [{
                    "id": combo_item.id,
                    "name": combo_item.product_id.with_context(display_default_code=False).display_name,
                    "quantity": quantity,
                    "price_unit": 0.0,
                    "price_unit_display": format_amount(self.env, 0.0, self.currency_id),
                    "subtotal_display": format_amount(self.env, 0.0, self.currency_id),
                }]
            price_manually_set = bool(raw_line.get("price_manually_set"))
            price_unit = (
                float(raw_line.get("price_unit") or 0.0)
                if price_manually_set
                else price
            )
            discount = min(max(float(raw_line.get("discount") or 0.0), 0.0), 100.0)
            amounts = self._cc_textile_tablet_draft_line_amounts(
                partner, price_product, price_unit, quantity, discount
            )
            stock = self._cc_textile_tablet_stock_payload(price_product, cart_quantities)
            rows.append({
                "id": raw_line.get("local_id") or raw_line.get("id") or f"draft-{index + 1}",
                "local_id": raw_line.get("local_id") or raw_line.get("id") or f"draft-{index + 1}",
                "product_id": product.id,
                "combo_item_id": combo_item.id,
                "name": product.with_context(display_default_code=False).display_name,
                "description": product.display_name,
                "default_code": product.default_code or "",
                "barcode": product.barcode or "",
                "quantity": quantity,
                "uom": product.uom_id.name,
                "price_unit": price_unit,
                "order_price_unit": amounts["price_unit"],
                "price_manually_set": price_manually_set,
                "discount": discount,
                "subtotal": amounts["subtotal"],
                "total": amounts["total"],
                "tax_amount": amounts["tax_amount"],
                "price_unit_display": format_amount(self.env, price_unit, self.currency_id),
                "subtotal_display": format_amount(self.env, amounts["subtotal"], self.currency_id),
                "total_display": format_amount(self.env, amounts["total"], self.currency_id),
                "is_combo": product.type == "combo",
                "image_url": product._cc_textile_tablet_image_url(),
                "linked_items": linked_items,
                **stock,
            })
        return rows

    def _cc_textile_tablet_draft_line_amounts(self, partner, product, price_unit, quantity, discount):
        product_taxes = product.taxes_id._filter_taxes_by_company(self.company_id)
        taxes = self.fiscal_position_id.map_tax(product_taxes)
        tax_price_unit = product._get_tax_included_unit_price_from_price(
            price_unit,
            product_taxes=product_taxes,
            fiscal_position=self.fiscal_position_id,
        )
        effective_price_unit = tax_price_unit * (1.0 - (discount / 100.0))
        tax_result = taxes.compute_all(
            effective_price_unit,
            currency=self.currency_id,
            quantity=quantity,
            product=product,
            partner=partner,
        )
        subtotal = tax_result["total_excluded"]
        total = tax_result["total_included"]
        return {
            "price_unit": tax_price_unit,
            "subtotal": subtotal,
            "total": total,
            "tax_amount": total - subtotal,
        }

    def _cc_textile_tablet_cart_quantities(self, raw_lines):
        quantities = defaultdict(float)
        for raw_line in raw_lines or []:
            product = self.env["product.product"].browse(int(raw_line.get("product_id") or 0)).exists()
            if not product:
                continue
            quantity = float(raw_line.get("quantity") or 0.0)
            if product.type == "combo":
                combo_item = self.env["product.combo.item"].browse(
                    int(raw_line.get("combo_item_id") or 0)
                ).exists()
                if combo_item and combo_item.product_id:
                    quantities[combo_item.product_id.id] += quantity
            else:
                quantities[product.id] += quantity
        return quantities

    def _get_cart_and_free_qty(self, product):
        if self.env.context.get("cc_textile_tablet_no_stock_cap"):
            # Tablet flows allow over-ordering: report a huge free qty so the
            # website_sale_stock cap in _verify_updated_quantity never bites.
            return 0.0, 1e9
        return super()._get_cart_and_free_qty(product)

    def _cc_textile_tablet_add_regular_product(self, product, quantity):
        self.ensure_one()
        values = self.with_context(cc_textile_tablet_no_stock_cap=True)._cart_add(
            product_id=product.id, quantity=quantity, uom_id=product.uom_id.id
        )
        if not values.get("quantity"):
            raise UserError(values.get("warning") or _("The product is not available."))
        return values

    def _cc_textile_tablet_add_combo_product(self, product, combo_item, quantity):
        self.ensure_one()
        values = self.with_context(
            skip_cart_verification=True, cc_textile_tablet_no_stock_cap=True
        )._cart_add(
            product_id=product.id,
            quantity=quantity,
            uom_id=product.uom_id.id,
        )
        parent_line = self.order_line.filtered(lambda line: line.id == values.get("line_id"))
        if not parent_line:
            raise UserError(values.get("warning") or _("The set could not be added."))

        child_values = self.with_context(
            skip_cart_verification=True, cc_textile_tablet_no_stock_cap=True
        )._cart_add(
            product_id=combo_item.product_id.id,
            quantity=quantity,
            uom_id=combo_item.product_id.uom_id.id,
            linked_line_id=parent_line.id,
            combo_item_id=combo_item.id,
            product_custom_attribute_values=[],
            no_variant_attribute_value_ids=[],
        )
        if not child_values.get("quantity"):
            warning = child_values.get("warning") or _("The selected set option is not available.")
            parent_line.unlink()
            raise UserError(warning)

        self._check_combo_quantities(parent_line)
        self._verify_cart_after_update()
        parent_line._check_validity()
        return values

    def _cc_textile_tablet_product_domain(self, order):
        domain = Domain.AND([
            Domain("active", "=", True),
            Domain("sale_ok", "=", True),
            Domain("company_id", "in", [False, order.company_id.id]),
            # Only show set combo products, not individual kit variant products
            Domain("product_tmpl_id.cc_textile_set_option_id", "=", False),
            Domain.OR([
                Domain("type", "!=", "combo"),
                Domain("product_tmpl_id.cc_textile_set_id", "!=", False),
            ]),
        ])
        partner = order.partner_id.commercial_partner_id
        customer_type = partner.cc_textile_customer_type_id
        if customer_type:
            domain &= Domain("product_tmpl_id.cc_textile_visible_customer_type_ids", "in", customer_type.id)
        if partner.state_id:
            domain &= Domain.OR([
                Domain("product_tmpl_id.cc_textile_visible_state_ids", "=", False),
                Domain("product_tmpl_id.cc_textile_visible_state_ids", "in", partner.state_id.id),
            ])
        return domain

    def _cc_textile_tablet_prices(self, products):
        self.ensure_one()
        if not products:
            return {}
        if not self.pricelist_id:
            return {product.id: product.lst_price for product in products}
        return self.pricelist_id._get_products_price(
            products=products,
            quantity=1.0,
            currency=self.currency_id,
            date=self.date_order,
        )

    def _cc_textile_tablet_price(self, product, quantity=1.0):
        self.ensure_one()
        if not product:
            return 0.0
        quantity = quantity or 1.0
        if not self.pricelist_id:
            return product.lst_price
        return self.pricelist_id._get_product_price(
            product,
            quantity=quantity,
            currency=self.currency_id,
            date=self.date_order,
        )

    def _cc_textile_tablet_product_payload(self, product, prices=None, cart_quantities=None):
        self.ensure_one()
        prices = prices or self._cc_textile_tablet_prices(product)
        price = prices.get(product.id, product.lst_price)
        stock = self._cc_textile_tablet_stock_payload(product, cart_quantities)
        textile_set = product.product_tmpl_id.cc_textile_set_id
        return {
            "id": product.id,
            "template_id": product.product_tmpl_id.id,
            "name": product.with_context(display_default_code=False).display_name,
            "display_name": product.display_name,
            "default_code": product.default_code or "",
            "barcode": product.barcode or "",
            "category_id": product.categ_id.id,
            "category": product.categ_id.display_name if product.categ_id else "",
            "uom": product.uom_id.name,
            "type": product.type,
            "is_combo": product.type == "combo",
            "is_textile_set": bool(textile_set),
            # The app keys its "Set" badge (and skips the free-qty badge) off
            # is_set — a combo/set product has no stock of its own.
            "is_set": bool(textile_set) or product.type == "combo",
            "set_id": textile_set.id,
            "set_option_count": len(textile_set.option_ids) if textile_set else 0,
            "price": price,
            "price_display": format_amount(self.env, price, self.currency_id),
            "image_url": product._cc_textile_tablet_image_url(),
            "has_variants": False,
            "variant_count": 1,
            **stock,
        }

    def _cc_textile_tablet_group_by_template(self, products, prices, cart_quantities=None):
        self.ensure_one()
        if not products:
            return []

        template_groups = defaultdict(list)
        for product in products:
            template_groups[product.product_tmpl_id.id].append(product)

        result = []
        for variants in template_groups.values():
            if len(variants) == 1 or variants[0].type == "combo":
                payload = self._cc_textile_tablet_product_payload(variants[0], prices, cart_quantities)
                result.append(payload)
            else:
                sorted_variants = sorted(variants, key=lambda p: prices.get(p.id, p.lst_price))
                representative = sorted_variants[0]
                payload = self._cc_textile_tablet_product_payload(representative, prices, cart_quantities)
                any_available = any(
                    self._cc_textile_tablet_stock_payload(v, cart_quantities)["is_available"]
                    for v in variants
                )
                template = representative.product_tmpl_id
                payload["has_variants"] = True
                payload["variant_count"] = len(variants)
                payload["name"] = template.with_context(display_default_code=False).name
                payload["display_name"] = template.name
                payload["default_code"] = ""
                payload["barcode"] = ""
                payload["is_available"] = any_available
                result.append(payload)
        return result

    def _cc_textile_tablet_combo_options_payload(self, product_id, raw_lines=None):
        self.ensure_one()
        product = self.env["product.product"].browse(product_id).exists()
        if not product or product.type != "combo":
            return []
        textile_set = product.product_tmpl_id.cc_textile_set_id
        if not textile_set:
            return []

        options = textile_set.option_ids.filtered(lambda option: option.product_id and option.combo_item_id)
        prices = self._cc_textile_tablet_prices(product)
        parent_price = prices.get(product.id, 0.0)
        cart_quantities = self._cc_textile_tablet_cart_quantities(raw_lines or [])
        rows = []
        for option in options.sorted(lambda option: (option.sequence, option.display_name)):
            stock = self._cc_textile_tablet_stock_payload(option.product_id, cart_quantities)
            option_price = parent_price + option.combo_item_id.extra_price
            rows.append({
                "id": option.id,
                "name": option.display_name,
                "product_id": option.product_id.id,
                "product_name": option.product_id.display_name,
                "combo_item_id": option.combo_item_id.id,
                "barcode": option.product_id.barcode or "",
                "price": option_price,
                "price_display": format_amount(self.env, option_price, self.currency_id),
                "image_url": option.product_id._cc_textile_tablet_image_url(),
                **stock,
            })
        return rows

    def _cc_textile_tablet_stock_payload(self, product, cart_quantities=None):
        self.ensure_one()
        product = product.with_context(warehouse_id=self._get_shop_warehouse_id())
        free_qty = product.free_qty
        cart_qty = cart_quantities.get(product.id, 0.0) if cart_quantities is not None else self._get_cart_qty(product.id)
        # The tablet never caps quantities: over-ordering is allowed and the
        # remaining free qty is shown as a (possibly negative) indicator.
        available_qty = (free_qty - cart_qty) if product.is_storable else free_qty
        return {
            "free_qty": free_qty,
            "cart_qty": cart_qty,
            "available_qty": available_qty,
            "max_qty": False,
            "is_available": (
                not product.is_storable
                or product.allow_out_of_stock_order
                or available_qty > 0
            ),
            "allow_out_of_stock_order": product.allow_out_of_stock_order,
            "is_storable": product.is_storable,
        }

    @api.model
    def _cc_textile_tablet_default_website(self):
        return self.env["website"].get_current_website() or self.env["website"].search([], limit=1)

    @api.model
    def _cc_textile_tablet_partner_payload(self, partner):
        if not partner:
            return {}
        customer_type = partner.cc_textile_customer_type_id
        pricelist = self._cc_textile_tablet_partner_pricelist(partner)
        mobile = partner.mobile if "mobile" in partner._fields else ""
        phone = partner.phone or mobile or ""
        return {
            "id": partner.id,
            "name": partner.display_name,
            "phone": phone,
            "mobile": mobile,
            "vat": partner.vat or "",
            "street": partner.street or "",
            "city": partner.city or "",
            "state": partner.state_id.display_name if partner.state_id else "",
            "customer_type": customer_type.display_name if customer_type else "",
            "customer_type_id": customer_type.id,
            "pricelist": pricelist.display_name if pricelist else "",
            "approval_state": partner.cc_textile_approval_state,
        }

    @api.model
    def _cc_textile_tablet_partner_pricelist(self, partner):
        customer_type = partner.cc_textile_customer_type_id
        return customer_type.pricelist_id or partner.property_product_pricelist

    @api.model
    def _cc_textile_tablet_currency_payload(self, currency):
        return {
            "id": currency.id,
            "name": currency.name,
            "symbol": currency.symbol,
            "position": currency.position,
        }

    @api.model
    def _cc_textile_tablet_whatsapp_available(self):
        return bool(
            self.env["ir.module.module"].sudo().search_count([
                ("name", "=", "whatsapp_sale"),
                ("state", "=", "installed"),
            ])
            and self.env.registry.get("whatsapp.composer")
        )


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _cc_textile_tablet_line_payload(self):
        self.ensure_one()
        price_line = self._cc_textile_tablet_price_line()
        price_lines = self._get_lines_with_price()
        subtotal = sum(price_lines.mapped("price_subtotal"))
        total = sum(price_lines.mapped("price_total"))
        order = self.order_id
        stock_product = price_line.product_id if price_line else self.product_id
        stock = order._cc_textile_tablet_stock_payload(stock_product) if stock_product else {}
        return {
            "id": self.id,
            "product_id": self.product_id.id,
            "name": self.product_id.with_context(display_default_code=False).display_name,
            "attributes": " / ".join(
                ptav.name
                for ptav in self.product_id.product_template_attribute_value_ids
            ),
            "description": self.name,
            "default_code": self.product_id.default_code or "",
            "barcode": self.product_id.barcode or "",
            "quantity": self.product_uom_qty,
            "uom": self.product_uom_id.name,
            "price_unit": price_line.price_unit if price_line else self.price_unit,
            "price_manually_set": True,
            "discount": self.discount,
            "subtotal": subtotal,
            "total": total,
            "price_unit_display": format_amount(self.env, price_line.price_unit if price_line else self.price_unit, self.currency_id),
            "subtotal_display": format_amount(self.env, subtotal, self.currency_id),
            "total_display": format_amount(self.env, total, self.currency_id),
            "is_combo": self.product_type == "combo",
            # Combo option + template id so the tablet edit flow can rebuild the
            # cart line key (product + combo option) and pre-fill quantities.
            "combo_item_id": (
                self.linked_line_ids.filtered("combo_item_id")[:1].combo_item_id.id
                if self.product_type == "combo"
                else False
            ),
            "template_id": self.product_id.product_tmpl_id.id,
            "image_url": self.product_id._cc_textile_tablet_image_url(),
            "linked_items": [
                {
                    "id": linked_line.id,
                    "product_id": linked_line.product_id.id,
                    "name": linked_line.product_id.with_context(display_default_code=False).display_name,
                    "attributes": " / ".join(
                        ptav.name
                        for ptav in linked_line.product_id.product_template_attribute_value_ids
                    ),
                    "quantity": linked_line.product_uom_qty,
                    "price_unit": linked_line.price_unit,
                    "price_unit_display": format_amount(self.env, linked_line.price_unit, self.currency_id),
                    "subtotal_display": format_amount(self.env, linked_line.price_subtotal, self.currency_id),
                }
                for linked_line in self.linked_line_ids.filtered("combo_item_id")
            ],
            **stock,
        }

    def _cc_textile_tablet_discount_line_payload(self):
        self.ensure_one()
        return {
            "id": self.id,
            "name": self.name,
            "amount": self.price_subtotal,
            "amount_display": format_amount(self.env, self.price_subtotal, self.currency_id),
        }

    def _cc_textile_tablet_price_line(self):
        self.ensure_one()
        if self.product_type == "combo":
            return self.linked_line_ids.filtered("combo_item_id")[:1]
        return self


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _cc_textile_tablet_image_url(self):
        self.ensure_one()
        return f"/web/image/product.product/{self.id}/image_128"
