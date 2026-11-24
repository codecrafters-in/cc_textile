import base64
import binascii
import functools
import hashlib
import io
import json
import logging
from ast import literal_eval
from datetime import timedelta
from urllib.parse import parse_qs, unquote_plus, urlparse

from werkzeug.exceptions import Forbidden, NotFound

from odoo import _, fields, http
from odoo.exceptions import AccessDenied, AccessError, MissingError, UserError, ValidationError
from odoo.fields import Domain
from odoo.http import request
from odoo.tools import html2plaintext

from odoo.addons.cc_textile_website_watermark.controllers import main as watermark

from odoo.addons.cc_textile_website_watermark.models.watermark_label import cc_textile_watermark_labels

from . import watermark as app_watermark

_logger = logging.getLogger(__name__)

API = "/fabtoryx/shop/v1"
PAGE_SIZE = 20
MAX_CANDIDATES = 2000
IMAGE_SIZES = (128, 256, 512, 1024)
PRODUCT_IMAGE_MODELS = {"product.template", "product.product", "product.image"}
# model -> image field; single-size fields are resized on the fly
PLAIN_IMAGE_MODELS = {
    "product.public.category": "image_{size}",
    "cc.textile.mobile.section": "image",
    "cc.textile.mobile.section.item": "image",
    "cc.textile.mobile.app": "logo",
    "res.company": "logo",
}
# Brand marks and the customer's own avatar are not catalogue pictures.
UNMARKED_IMAGE_MODELS = {"cc.textile.mobile.app", "res.company", "res.partner"}
SORTS = {
    "featured": "website_sequence asc, id desc",
    "newest": "create_date desc, id desc",
    "name": "name asc, id asc",
    # price / discount sorts are computed on the customer's pricelist below
    "price_asc": None,
    "price_desc": None,
    "discount": None,
}


class ShopError(Exception):
    def __init__(self, message, code="error"):
        super().__init__(message)
        self.code = code


def shop_route(path, geo=True, shop=True, methods=("POST",)):
    """A customer-app JSON endpoint.

    * authenticated by the device session token (``auth="fabtoryx_shop"``),
    * served as a logged-in website request (``website=True``) so every
      website / cc_textile rule applies,
    * refused while a fenced customer's location is stale or outside
      (``geo``) and, when ``shop``, while the customer has no shop access.

    The body is JSON; the reply is ``{"ok": true, "data": ...}`` or
    ``{"ok": false, "code": ..., "error": ...}`` (HTTP 200, so the app can tell
    business refusals from transport errors; 401 means "sign in again").
    """

    def decorator(func):
        @http.route(
            f"{API}/{path}",
            type="http",
            auth="fabtoryx_shop",
            website=True,
            multilang=False,
            sitemap=False,
            csrf=False,
            save_session=False,
            methods=[*methods, "OPTIONS"],  # browser preflight, see ir.http
        )
        @functools.wraps(func)
        def wrapper(self, **kwargs):
            try:
                session = request.cc_mobile_session
                session._touch()
                if geo:
                    gate = session._geo_gate()
                    if gate:
                        raise ShopError(gate[1], gate[0])
                if shop and not self._access()["has_access"]:
                    raise ShopError(_("Your shop access is not active yet."), "no_access")
                data = self._body()
                return request.make_json_response({"ok": True, "data": func(self, data, **kwargs)})
            except ShopError as err:
                request.env.cr.rollback()
                return request.make_json_response({"ok": False, "code": err.code, "error": str(err)})
            except (UserError, ValidationError, AccessError, AccessDenied, MissingError) as err:
                request.env.cr.rollback()
                message = err.args[0] if err.args else str(err)
                return request.make_json_response({"ok": False, "code": "user_error", "error": str(message)})

        return wrapper

    return decorator


def _num(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class FabtoryxShop(http.Controller):

    # ── plumbing ──────────────────────────────────────────────────────────────
    def _body(self):
        try:
            raw = request.httprequest.get_data(as_text=True)
            data = json.loads(raw) if raw else {}
            return data if isinstance(data, dict) else {}
        except (TypeError, ValueError):
            return {}

    def _endpoint(self, path, method="POST"):
        """The fully extended website controller endpoint behind ``path``.

        Calling it runs the website's own handler -- with every override the
        installed cc_textile modules stack on top (trial / visibility / set
        guards, Order Now, transport partner) -- instead of re-implementing it.
        """
        adapter = request.env["ir.http"].routing_map().bind_to_environ(request.httprequest.environ)
        rule, _args = adapter.match(path, method=method, return_rule=True)
        return rule.endpoint

    def _controller(self, path):
        return self._endpoint(path).func.__self__

    def _access(self):
        website = request.website
        is_agent = bool(website.cc_textile_is_current_user_agent())
        is_trial = bool(website.cc_textile_is_trial_visitor())
        has_access = bool(website.has_ecommerce_access())
        return {
            "has_access": has_access,
            "is_agent": is_agent,
            "is_trial": is_trial,
            "can_order": has_access and not is_agent and not is_trial,
            "show_prices": not is_agent,
        }

    def _currency(self):
        currency = request.website.currency_id
        return {
            "name": currency.name,
            "symbol": currency.symbol,
            "position": currency.position,
            "decimals": currency.decimal_places,
        }

    def _image_url(self, record, size=512):
        if not record:
            return False
        stamp = int((record.write_date or record.create_date or fields.Datetime.now()).timestamp())
        # watermark mode + version are in the address, so phones refetch when
        # the shop switches between painted and baked watermarks
        mode = self._wm_mode()
        tag = f"{app_watermark.VERSION}-{mode}" if mode == "image" else mode
        return f"{API}/image/{record._name}/{record.id}/{size}?v={stamp}-{tag}"

    def _templates_with_image(self, templates):
        """Ids of templates that have a main picture -- one query instead of
        reading every image binary (memoised for the request)."""
        known = getattr(request, "_fabtoryx_has_image", None)
        if known is None:
            known = request._fabtoryx_has_image = {}
        missing = [tid for tid in templates.ids if tid not in known]
        if missing:
            with_image = set(request.env["ir.attachment"].sudo().search([
                ("res_model", "=", "product.template"), ("res_field", "=", "image_128"),
                ("res_id", "in", missing),
            ]).mapped("res_id"))
            known.update({tid: tid in with_image for tid in missing})
        return {tid for tid in templates.ids if known.get(tid)}

    def _template_image_url(self, template, size=512):
        template = template.sudo()
        if template.id in self._templates_with_image(template):
            return self._image_url(template, size)
        image = template.product_template_image_ids.filtered("image_128")[:1]
        return self._image_url(image, size) if image else False

    def _detail_domain(self):
        """What /shop/<product> lets a customer open: published, sellable on
        this website and visible to their customer type / state -- but not
        collapsed to design covers like the listing."""
        website = request.website
        return Domain.AND([
            website._product_domain(),
            website.website_domain(),
            [("is_published", "=", True)],
            [("company_id", "in", [False, website.company_id.id])],
            website._cc_textile_product_template_visibility_domain(),
        ])

    def _visible_template(self, template_id):
        template = request.env["product.template"].search(
            Domain.AND([self._detail_domain(), [("id", "=", _int(template_id))]]), limit=1,
        )
        if not template:
            raise ShopError(_("This product is not available."), "not_found")
        return template

    # ── product cards ─────────────────────────────────────────────────────────
    def _kind(self, template):
        template = template.sudo()
        kit = template.cc_textile_bundle_id
        if kit:
            return kit.kind or "bundle"
        if template.cc_textile_set_id:
            return "set_selector"
        if template.type == "combo":
            return "combo"
        if template.product_variant_count > 1:
            return "variant"
        return "simple"

    def _prices(self, templates):
        if not templates or not self._access()["show_prices"]:
            return {}
        return templates._get_sales_prices(request.website)

    def _wishlist_template_ids(self):
        cached = getattr(request, "_fabtoryx_wishlist_ids", None)
        if cached is not None:
            return cached
        ids = self._wishlist_template_ids_uncached()
        request._fabtoryx_wishlist_ids = ids
        return ids

    def _wishlist_template_ids_uncached(self):
        partner = request.env.user.partner_id
        lines = request.env["product.wishlist"].sudo().search([
            ("partner_id", "=", partner.id), ("website_id", "=", request.website.id),
        ])
        return set(lines.product_id.product_tmpl_id.ids)

    def _in_stock(self, template):
        template = template.sudo()
        if not template.is_storable or getattr(template, "allow_out_of_stock_order", False):
            return True
        return template.qty_available > 0

    def _card_options(self, template):
        """What else this design comes in, for chips on the product card.

        Design-family siblings first (the website's Colour / Size row: same
        visibility, no prices), else the template's own variant attributes.
        ``[{"name": "Size", "values": [{"label", "swatch", "current"}]}]``.
        """
        sudo = template.sudo()
        if sudo.cc_textile_design_family_id and hasattr(template, "_cc_textile_get_design_family_rows"):
            return [
                {
                    "name": str(row["heading"]),
                    "values": [
                        {"label": member["label"] or "", "swatch": member["swatch"] or "", "current": member["is_current"]}
                        for member in row["members"]
                    ],
                }
                for row in template._cc_textile_get_design_family_rows()
            ]
        if sudo.product_variant_count < 2:
            return []
        options = []
        for line in sudo.valid_product_template_attribute_line_ids:
            if line.attribute_id.create_variant == "no_variant" or len(line.value_ids) < 2:
                continue
            options.append({
                "name": line.attribute_id.name,
                "values": [
                    {"label": value.name, "swatch": value.html_color or "", "current": False}
                    for value in line.value_ids
                ][:8],
            })
        return options[:2]

    # ── watermark ─────────────────────────────────────────────────────────────
    def _wm_mode(self):
        """Same setting as the website: 'style' (label painted over normal,
        cached pictures -- fast), 'image' (baked into the pixels) or 'none'."""
        website = request.website
        return (website.cc_textile_watermark_mode or "style") if website.cc_textile_watermark_enabled else "none"

    def _wm_label(self, template):
        """'#<customer id>-<design number>', exactly like the website overlay."""
        if not template:
            return ""
        return cc_textile_watermark_labels(request.env.user.partner_id.id, template.sudo().name)[0]

    def _cards(self, templates, prices=None):
        templates = templates.exists()
        prices = self._prices(templates) if prices is None else prices
        wishlist = self._wishlist_template_ids()
        # batch what every card reads: one picture lookup, one stock computation
        self._templates_with_image(templates)
        storable = templates.sudo().filtered("is_storable")
        storable.mapped("qty_available")
        show_prices = self._access()["show_prices"]
        cards = []
        for template in templates:
            sudo = template.sudo()
            price_data = prices.get(template.id, {})
            price = price_data.get("price_reduce")
            base = price_data.get("base_price")
            kind = self._kind(template)
            pieces = sudo.cc_textile_bundle_id._cc_textile_piece_count() if kind == "bundle" else 0
            ribbon = sudo.website_ribbon_id
            cards.append({
                "id": template.id,
                "name": sudo.name,
                "code": sudo.default_code or "",
                "eyebrow": sudo._cc_textile_card_eyebrow() if hasattr(sudo, "_cc_textile_card_eyebrow") else "",
                "kind": kind,
                "image": self._template_image_url(template),
                "price": price if show_prices else None,
                "base_price": base if show_prices and base and base > (price or 0) else None,
                "discount_pct": int(round((base - price) * 100 / base)) if show_prices and base and price and base > price else 0,
                "pieces": pieces,
                "per_piece": (price / pieces) if show_prices and price and pieces and pieces > 1 else None,
                "ribbon": {
                    "name": ribbon.name,
                    "bg": getattr(ribbon, "bg_color", "") or "",
                    "fg": getattr(ribbon, "text_color", "") or "",
                } if ribbon else None,
                "in_stock": self._in_stock(template),
                "in_wishlist": template.id in wishlist,
                "options": self._card_options(template),
                "wm": self._wm_label(template),
            })
        return cards

    # ── session ───────────────────────────────────────────────────────────────
    @shop_route("session/status", geo=False, shop=False)
    def session_status(self, data):
        session = request.cc_mobile_session
        user = request.env.user
        partner = user.partner_id.sudo()
        commercial = partner.commercial_partner_id
        website = request.website
        access = self._access()
        fence = request.env["cc.textile.geo.fence"]._fence_for_partner(partner)
        from odoo.addons.cc_textile_customer_approval.controllers.main import _cc_textile_state_message
        cart = request.cart if access["can_order"] else request.env["sale.order"]
        trial_expires = website.cc_textile_trial_expires_at() if access["is_trial"] else False
        return {
            "user": {
                "uid": user.id,
                "partner_id": partner.id,
                "name": partner.name,
                "shop_name": commercial.name if commercial != partner else (partner.company_name or ""),
                "phone": partner.phone or "",
                "email": partner.email or "",
                "city": partner.city or commercial.city or "",
                "state": (commercial.state_id or partner.state_id).name or "",
                "customer_type": commercial.cc_textile_customer_type_id.name or "",
                "avatar": self._image_url(partner, 128) if partner.image_128 else False,
                "watermark": watermark._build_watermark_text(partner),
            },
            "approval": {
                "state": partner.cc_textile_approval_state,
                "details_submitted": partner.cc_textile_details_submitted,
                "locked": partner.cc_textile_is_locked_for_edit(),
                "message": _cc_textile_state_message(partner),
            },
            "access": {
                **access,
                "trial_expires_at": fields.Datetime.to_string(trial_expires) if trial_expires else False,
                "trial_notice": website.cc_textile_trial_notice() if access["is_trial"] else "",
            },
            "geo": {
                "required": request.env["cc.textile.geo.fence"]._location_required(partner),
                "fenced_state": fence.state_id.name if fence else "",
                "max_age_minutes": session._geo_max_age_minutes(),
                "status": session.geo_status or False,
            },
            "shop": {
                "name": website.name,
                "company": website.company_id.name,
                "currency": self._currency(),
                "brand_color": self._app().accent_color,
                "support_whatsapp": self._support_whatsapp(),
                "order_now": bool(website.cc_textile_order_without_payment),
                "min_order_amount": website.cc_textile_min_order_amount or 0.0,
                "prices_include_tax": website.show_line_subtotals_tax_selection == "tax_included",
            },
            "brand": self._brand(),
            "watermark": {
                "mode": self._wm_mode(),
                "opacity": request.website.cc_textile_watermark_opacity or 52,
                "short": cc_textile_watermark_labels(partner.id, "")[1],
            },
            "announcements": [a.message for a in self._app()._active_announcements()],
            "counts": {
                "cart": cart.cart_quantity if cart else 0,
                "wishlist": len(self._wishlist_template_ids()) if access["has_access"] else 0,
            },
        }

    @shop_route("session/geo", geo=False, shop=False)
    def session_geo(self, data):
        session = request.cc_mobile_session
        partner = request.env.user.partner_id
        previous = session.geo_status
        result = request.env["cc.textile.geo.fence"]._evaluate_partner_location(partner, data.get("geo"))
        session._store_geo(result)
        if not result["ok"] and previous != result["code"] and result["code"] != "geo_required":
            request.env["cc.textile.mobile.event"]._log(
                "geo_blocked", session=session, geo_result=result, note=result["code"],
            )
        return {"allowed": result["ok"], "code": result["code"], "message": result["message"]}

    @shop_route("session/event", geo=False, shop=False)
    def session_event(self, data):
        event_type = data.get("type")
        if event_type not in ("screenshot", "screen_record"):
            raise ShopError(_("Unknown event."))
        request.env["cc.textile.mobile.event"]._log(
            event_type,
            session=request.cc_mobile_session,
            screen=str(data.get("screen") or "")[:120],
        )
        return {"logged": True}

    @shop_route("session/logout", geo=False, shop=False)
    def session_logout(self, data):
        session = request.cc_mobile_session
        request.env["cc.textile.mobile.event"]._log("logout", session=session)
        session._revoke(_("Signed out"))
        return {"logged_out": True}

    # ── account / approval details ────────────────────────────────────────────
    def _selection(self, model, field):
        return [
            {"value": value, "label": label}
            for value, label in request.env[model]._fields[field]._description_selection(request.env)
        ]

    @shop_route("account/details", shop=False)
    def account_details(self, data):
        partner = request.env.user.partner_id.sudo()
        india = request.env.ref("base.in", raise_if_not_found=False)
        country = partner.country_id or india
        states = request.env["res.country.state"].sudo().search([("country_id", "=", country.id)]) if country else []
        return {
            "values": {
                "name": partner.name or "",
                "email": partner.email or "",
                "phone": partner.phone or "",
                "company_name": partner.commercial_company_name or partner.company_name or "",
                "vat": partner.vat or "",
                "street": partner.street or "",
                "street2": partner.street2 or "",
                "city": partner.city or "",
                "zip": partner.zip or "",
                "state_id": partner.state_id.id or False,
                "country_id": country.id if country else False,
                "business_type": partner.cc_textile_business_type or "",
                "gst_available": partner.cc_textile_gst_available,
                "interested_product": partner.cc_textile_interested_product or "",
                "interested_product_other": partner.cc_textile_interested_product_other or "",
            },
            "locked": partner.cc_textile_is_locked_for_edit(),
            "options": {
                "states": [{"id": state.id, "name": state.name} for state in states],
                "business_types": self._selection("res.partner", "cc_textile_business_type"),
                "interested_products": self._selection("res.partner", "cc_textile_interested_product"),
            },
        }

    @shop_route("account/details/submit", shop=False)
    def account_details_submit(self, data):
        """Submit the B2B details through the website's own /my/address/submit
        (cc_textile_customer_approval's override validates, moves the customer
        to pending review, notifies reviewers and WhatsApps the customer)."""
        partner = request.env.user.partner_id.sudo()
        values = data.get("values") or {}
        india = request.env.ref("base.in", raise_if_not_found=False)
        form = {
            "partner_id": str(partner.id),
            "address_type": "billing",
            "cc_textile_approval_submit": "1",
            "name": values.get("name") or partner.name or "",
            "email": values.get("email") or "",
            "phone": values.get("phone") or partner.phone or "",
            "company_name": values.get("company_name") or "",
            "vat": values.get("vat") or "",
            "street": values.get("street") or "",
            "street2": values.get("street2") or "",
            "city": values.get("city") or "",
            "zip": values.get("zip") or "",
            "state_id": str(values.get("state_id") or ""),
            "country_id": str(values.get("country_id") or (india.id if india else "")),
            "cc_textile_business_type": values.get("business_type") or "",
            "cc_textile_gst_available": "1" if values.get("gst_available") else "",
            "cc_textile_interested_product": values.get("interested_product") or "",
            "cc_textile_interested_product_other": values.get("interested_product_other") or "",
        }
        response = self._endpoint("/my/address/submit")(**form)
        payload = response.get_data(as_text=True) if hasattr(response, "get_data") else response
        try:
            feedback = json.loads(payload or "{}")
        except (TypeError, ValueError):
            feedback = {}
        if not feedback.get("redirectUrl"):
            messages = feedback.get("messages") or [_("Please check the highlighted fields.")]
            raise ShopError(" ".join(str(message) for message in messages), "invalid")
        partner.invalidate_recordset()
        return {"submitted": True, "state": partner.cc_textile_approval_state}

    # ── home ──────────────────────────────────────────────────────────────────
    def _app(self):
        return request.env["cc.textile.mobile.app"]._get_app(request.website).sudo()

    def _listing_domain(self):
        return request.website.sale_product_domain()

    def _bundle_domain(self, kind="bundle"):
        # customers cannot read cc.textile.bundle, so resolve the kits first
        kits = request.env["cc.textile.bundle"].sudo().search([("kind", "=", kind)])
        return Domain("cc_textile_bundle_id", "in", kits.ids)

    def _products_from(self, source, limit, tag=None, category=None, products=None, snippet_filter=None):
        """Visible templates for a product source (rails, grids, tabs)."""
        Template = request.env["product.template"]
        domain = Domain(self._listing_domain())
        limit = max(1, min(limit or 12, 40))
        source = source or "newest"
        if source == "tag" and tag:
            return Template.search(domain & Domain.OR([
                [("product_tag_ids", "in", tag.id)],
                [("product_variant_ids.additional_product_tag_ids", "in", tag.id)],
            ]), order="create_date desc", limit=limit)
        if source == "category" and category:
            return Template.search(domain & Domain("public_categ_ids", "child_of", category.id),
                                   order=SORTS["featured"], limit=limit)
        if source == "bundles":
            return Template.search(domain & self._bundle_domain(), order="create_date desc", limit=limit)
        if source == "manual" and products:
            visible = set(Template.search(domain & Domain("id", "in", products.ids)).ids)
            return Template.browse([tid for tid in products.ids if tid in visible][:limit])
        if source == "best_sellers":
            since = fields.Datetime.now() - timedelta(days=90)
            groups = request.env["sale.order.line"].sudo()._read_group(
                [("order_id.state", "=", "sale"), ("order_id.date_order", ">=", since),
                 ("product_id", "!=", False), ("linked_line_id", "=", False)],
                ["product_id"], ["product_uom_qty:sum"], order="product_uom_qty:sum desc", limit=400,
            )
            ranked = list(dict.fromkeys(product.product_tmpl_id.id for product, _qty in groups if product))
            visible = set(Template.search(domain & Domain("id", "in", ranked)).ids)
            return Template.browse([tid for tid in ranked if tid in visible][:limit])
        if source == "discounted":
            candidates = Template.search(domain, order="create_date desc", limit=300)
            prices = self._prices(candidates)
            return candidates.filtered(
                lambda t: prices.get(t.id, {}).get("base_price", 0) > prices.get(t.id, {}).get("price_reduce", 0)
            )[:limit]
        if source == "snippet_filter" and snippet_filter and snippet_filter.filter_id:
            filter_sudo = snippet_filter.filter_id.sudo()
            model = filter_sudo.model_id
            records = request.env[model].with_context(**literal_eval(filter_sudo.context or "{}")).search(
                filter_sudo._get_eval_domain(),
                order=",".join(literal_eval(filter_sudo.sort or "[]")) or None,
                limit=limit * 4,
            )
            ranked = list(dict.fromkeys(
                records.product_tmpl_id.ids if model == "product.product" else records.ids
            ))
            visible = set(Template.search(domain & Domain("id", "in", ranked)).ids)
            return Template.browse([tid for tid in ranked if tid in visible][:limit])
        return Template.search(domain, order="create_date desc", limit=limit)

    def _section_products(self, section):
        return self._products_from(
            section.product_source, section.limit, tag=section.product_tag_id, category=section.category_id,
            products=section.product_ids, snippet_filter=section.snippet_filter_id,
        )

    def _source_link(self, section):
        link = section._link_payload()
        if link["type"] != "none":
            return link
        source = section.product_source
        if source == "tag" and section.product_tag_id:
            return {"type": "tag", "tag_id": section.product_tag_id.id, "title": section.product_tag_id.name}
        if source == "category" and section.category_id:
            return {"type": "category", "category_id": section.category_id.id, "title": section.category_id.name}
        if source == "bundles":
            return {"type": "bundles", "title": section.name}
        if source == "newest":
            return {"type": "all", "sort": "newest", "title": section.name}
        if source == "discounted":
            return {"type": "all", "sort": "discount", "title": section.name}
        return {"type": "none"}

    # pictures -- see doc/customer_app.md "Where every image comes from"
    def _first_product_image(self, extra_domain=None):
        domain = Domain(self._listing_domain()) & Domain("image_128", "!=", False)
        if extra_domain is not None:
            domain &= Domain(extra_domain)
        template = request.env["product.template"].search(domain, order="create_date desc", limit=1)
        return self._image_url(template, 1024) if template else False

    def _category_image(self, category, size=256):
        """``(url, is_fallback)``: the category's own picture, else a product photo from it."""
        if category.sudo().image_128:
            return self._image_url(category, size), False
        url = self._first_product_image(Domain("public_categ_ids", "child_of", category.id))
        return url, bool(url)

    def _link_picture(self, record):
        """A product photo that matches where ``record`` links to."""
        kind = record.link_type
        if kind == "product" and record.link_product_tmpl_id:
            template = request.env["product.template"].search(
                Domain.AND([self._detail_domain(), [("id", "=", record.link_product_tmpl_id.id)]]), limit=1)
            return self._template_image_url(template, 1024) if template else False
        if kind == "category" and record.link_category_id:
            return self._category_image(record.link_category_id, 1024)[0]
        if kind == "tag" and record.link_tag_id:
            return self._first_product_image(Domain.OR([
                [("product_tag_ids", "in", record.link_tag_id.id)],
                [("product_variant_ids.additional_product_tag_ids", "in", record.link_tag_id.id)],
            ]))
        if kind == "bundles":
            return self._first_product_image(self._bundle_domain())
        if kind == "price" and record.link_max_price:
            # list price is close enough to pick a picture for the range
            return self._first_product_image(Domain.AND([
                [("list_price", ">=", record.link_min_price or 0)], [("list_price", "<=", record.link_max_price)],
            ]))
        if kind == "search" and record.link_query:
            return self._first_product_image(Domain.OR([
                [("name", "ilike", record.link_query)], [("public_categ_ids.name", "ilike", record.link_query)],
            ]))
        if kind == "all":
            return self._first_product_image()
        return False

    def _picture(self, record, size=1024, any_product=False):
        """``(url, is_fallback)`` for a widget or item picture.

        Own upload -> chosen product photo -> photo matching the link ->
        (``any_product``) newest product photo -> ``(False, True)``: the app
        draws a text card instead.
        """
        if record.image:
            return self._image_url(record, size), False
        chosen = record.image_product_id
        if chosen:
            template = request.env["product.template"].search(
                Domain.AND([self._detail_domain(), [("id", "=", chosen.id)]]), limit=1)
            if template and self._template_image_url(template):
                return self._template_image_url(template, size), False
        url = self._link_picture(record)
        if not url and record._name == "cc.textile.mobile.section":
            if record.product_source == "category" and record.category_id:
                url = self._category_image(record.category_id, size)[0]
            elif record.product_source == "tag" and record.product_tag_id:
                url = self._first_product_image([("product_tag_ids", "in", record.product_tag_id.id)])
        if not url and any_product:
            url = self._first_product_image()
        return url or False, True

    def _item_payload(self, item, size=1024, any_product=False):
        url, fallback = self._picture(item, size, any_product=any_product)
        return {
            "title": item.name or "",
            "subtitle": item.subtitle or "",
            "body": item.body or "",
            "cta": item.cta_label or "",
            "icon": item.icon or "",
            "rating": item.rating or 0,
            "image": url,
            "image_fallback": fallback,
            "background": item.background_color or "",
            "link": item._link_payload(),
        }

    def _top_categories(self, limit=12, parent=None):
        counts = self._category_counts()
        domain = [("parent_id", "=", parent.id if parent else False)]
        categories = request.env["product.public.category"].search(
            Domain.AND([request.website.website_domain(), domain]), order="sequence, name",
        )
        rows = []
        for category in categories:
            if not counts.get(category.id):
                continue
            url, fallback = self._category_image(category)
            rows.append({
                "title": category.name,
                "subtitle": "",
                "count": counts.get(category.id, 0),
                "image": url,
                "image_fallback": fallback,
                "link": {"type": "category", "category_id": category.id, "title": category.name},
            })
        return rows[:limit]

    def _brand(self):
        app = self._app()
        company = request.website.company_id.sudo()
        if app.logo:
            logo = f"{API}/image/cc.textile.mobile.app/{app.id}/256?v={int(app.write_date.timestamp())}"
        elif company.logo:
            stamp = int((company.write_date or fields.Datetime.now()).timestamp())
            logo = f"{API}/image/res.company/{company.id}/256?v={stamp}"
        else:
            logo = False
        return {
            "name": app._brand_name(),
            "tagline": app.tagline or "",
            "logo": logo,
            "accent": app.accent_color,
            "card_style": app.card_style,
            "radius": app.corner_radius,
            "header_style": app.header_style,
        }

    def _support_whatsapp(self):
        return (
            self._app().support_whatsapp
            or request.env["ir.config_parameter"].sudo().get_param("cc_textile_mobile_shop.support_whatsapp")
            or request.website.cc_textile_trial_contact_phone() or ""
        )

    def _home_block(self, section, symbol):
        kind = section.section_type
        block = {
            "id": section.id,
            "type": kind,
            "title": section.name,
            "subtitle": section.subtitle or "",
            "cta": section.cta_label or "",
            "background": section.background_color or "",
            "link": section._link_payload(),
        }
        if kind in ("hero", "promo_banner", "countdown"):
            if kind == "countdown":
                if not section.ends_at or section.ends_at <= fields.Datetime.now():
                    return None
                block["ends_at"] = section.ends_at.isoformat() + "Z"
            url, fallback = self._picture(section, 1024, any_product=kind == "hero")
            block.update(image=url, image_fallback=fallback)
        elif kind == "text_banner":
            pass
        elif kind == "banner_carousel":
            block["items"] = [self._item_payload(item) for item in section.item_ids]
        elif kind in ("category_circles", "category_grid", "story_circles"):
            items = [self._item_payload(item, 256) for item in section.item_ids]
            for item, record in zip(items, section.item_ids):
                if not item["image"] and record.link_type == "category" and record.link_category_id:
                    item["image"], item["image_fallback"] = self._category_image(record.link_category_id)
            if not items:
                items = self._top_categories(16 if kind == "category_grid" else 12, parent=section.category_id or None)
            block["items"] = items
        elif kind == "image_tiles":
            block["layout"] = section.tile_layout or "grid"
            block["items"] = [self._item_payload(item, 512) for item in section.item_ids]
        elif kind in ("product_rail", "product_grid", "bundle_spotlight", "product_carousel"):
            if kind == "bundle_spotlight":
                products = self._products_from(section.product_source if section.product_source in ("bundles", "manual") else "bundles",
                                               section.limit, products=section.product_ids)
            else:
                products = self._section_products(section)
            block["products"] = self._cards(products)
            block["link"] = self._source_link(section) if kind != "bundle_spotlight" else (
                section._link_payload() if section.link_type != "none" else {"type": "bundles", "title": section.name})
        elif kind == "product_tabs":
            tabs = []
            for item in section.item_ids:
                products = self._products_from(item.product_source, section.limit or 10,
                                               tag=item.link_tag_id, category=item.link_category_id)
                if not products:
                    continue
                link = item._link_payload()
                if link["type"] == "none":
                    link = {"type": "bundles", "title": item.name} if item.product_source == "bundles" else {
                        "type": "all", "sort": "discount" if item.product_source == "discounted" else "newest", "title": item.name}
                tabs.append({"title": item.name or "", "products": self._cards(products), "link": link})
            block["tabs"] = tabs
        elif kind == "featured_product":
            product = section.product_id and request.env["product.template"].search(
                Domain.AND([self._detail_domain(), [("id", "=", section.product_id.id)]]), limit=1)
            if not product:
                return None
            block["product"] = self._cards(product)[0]
            block["image"] = self._template_image_url(product, 1024)
        elif kind == "recently_viewed":
            pass  # the app fills it from what this phone opened
        elif kind == "price_rail":
            if not self._access()["show_prices"]:
                return None
            points = [_num(point) for point in (section.price_points or "").split(",") if _num(point) > 0]
            block["items"] = [
                {"title": _("Under %(symbol)s%(amount)s", symbol=symbol, amount=int(point)),
                 "link": {"type": "price", "min_price": 0, "max_price": point}}
                for point in points
            ]
        elif kind in ("promises", "testimonials"):
            block["items"] = [self._item_payload(item, 256) for item in section.item_ids]
        elif kind == "whatsapp_cta":
            number = self._support_whatsapp()
            if not number:
                return None
            block["phone"] = number
        return block

    # Widgets with nothing to look up are always sent in full.
    CHEAP_WIDGETS = ("text_banner", "promises", "testimonials", "price_rail", "whatsapp_cta", "recently_viewed")

    def _shell(self, section):
        """A placeholder the app fills with ``home/section`` when it scrolls near."""
        return {
            "id": section.id,
            "type": section.section_type,
            "title": section.name,
            "subtitle": section.subtitle or "",
            "cta": section.cta_label or "",
            "background": section.background_color or "",
            "link": section._link_payload(),
            "lazy": True,
        }

    @staticmethod
    def _is_empty(block):
        return any(key in block for key in ("items", "products", "tabs")) and not (
            block.get("items") or block.get("products") or block.get("tabs")
        )

    @shop_route("home")
    def home(self, data):
        """The home widgets; only the first ``eager`` are built now (fast first
        screen), the rest come back as lazy shells. ``eager: 0`` = all."""
        symbol = request.website.currency_id.symbol
        eager = _int(data.get("eager"), 0)
        blocks = []
        for index, section in enumerate(
            request.env["cc.textile.mobile.section"]._for_current_customer(request.website)
        ):
            if eager and index >= eager and section.section_type not in self.CHEAP_WIDGETS:
                blocks.append(self._shell(section))
                continue
            block = self._home_block(section, symbol)
            if block and not self._is_empty(block):
                blocks.append(block)
        return {"sections": blocks}

    @shop_route("home/section")
    def home_section(self, data):
        """One home widget, for the lazy shells. ``null`` = nothing to show."""
        section = request.env["cc.textile.mobile.section"]._for_current_customer(request.website).filtered(
            lambda s: s.id == _int(data.get("section_id"))
        )
        if not section:
            return {"section": None}
        block = self._home_block(section, request.website.currency_id.symbol)
        return {"section": None if not block or self._is_empty(block) else block}

    # ── categories ────────────────────────────────────────────────────────────
    def _category_counts(self):
        """Product count per public category, rolled up to the ancestors
        (memoised for the request: several widgets ask)."""
        cached = getattr(request, "_fabtoryx_category_counts", None)
        if cached is not None:
            return cached
        counts = self._category_counts_uncached()
        request._fabtoryx_category_counts = counts
        return counts

    def _category_counts_uncached(self):
        templates = request.env["product.template"].search(self._listing_domain())
        counts = {}
        for template in templates.sudo():
            seen = set()
            for category in template.public_categ_ids:
                for ancestor_id in (int(cid) for cid in (category.parent_path or "").split("/") if cid):
                    if ancestor_id not in seen:
                        seen.add(ancestor_id)
                        counts[ancestor_id] = counts.get(ancestor_id, 0) + 1
        return counts

    @shop_route("categories")
    def categories(self, data):
        counts = self._category_counts()
        categories = request.env["product.public.category"].search(
            request.website.website_domain(), order="sequence, name",
        ).filtered(lambda category: counts.get(category.id))

        def node(category):
            return {
                "id": category.id,
                "name": category.name,
                "count": counts.get(category.id, 0),
                "image": self._image_url(category, 256) if category.image_128 else False,
                "children": [node(child) for child in category.child_id.sorted(lambda c: (c.sequence, c.name))
                             if child in categories],
            }

        return {"categories": [node(category) for category in categories if not category.parent_id]}

    # ── product search ────────────────────────────────────────────────────────
    def _search_domain(self, data):
        parts = [Domain(self._listing_domain())]
        if _int(data.get("category_id")):
            parts.append(Domain("public_categ_ids", "child_of", _int(data.get("category_id"))))
        if _int(data.get("tag_id")):
            tag = _int(data.get("tag_id"))
            parts.append(Domain.OR([
                [("product_tag_ids", "in", tag)],
                [("product_variant_ids.additional_product_tag_ids", "in", tag)],
            ]))
        for word in (data.get("query") or "").split()[:6]:
            parts.append(Domain.OR([
                [("name", "ilike", word)],
                [("default_code", "ilike", word)],
                [("product_variant_ids.default_code", "ilike", word)],
                [("product_variant_ids.barcode", "ilike", word)],
                [("public_categ_ids.name", "ilike", word)],
            ]))
        values = request.env["product.attribute.value"].browse(
            [_int(vid) for vid in (data.get("attribute_value_ids") or []) if _int(vid)]
        ).exists()
        for attribute in values.attribute_id:
            parts.append(Domain(
                "attribute_line_ids.value_ids", "in", values.filtered(lambda v: v.attribute_id == attribute).ids,
            ))
        kind = data.get("kind")
        if kind in ("bundle", "set"):
            # customers cannot read cc.textile.bundle, so resolve the kits first
            kits = request.env["cc.textile.bundle"].sudo().search([("kind", "=", kind)])
            parts.append(Domain("cc_textile_bundle_id", "in", kits.ids))
        return Domain.AND(parts)

    def _facets(self, templates, prices):
        lines = request.env["product.template.attribute.line"].sudo().search([
            ("product_tmpl_id", "in", templates.ids),
        ])
        attributes = {}
        for line in lines:
            entry = attributes.setdefault(line.attribute_id, {})
            for value in line.value_ids:
                entry[value] = entry.get(value, 0) + 1
        facets = []
        for attribute in sorted(attributes, key=lambda a: (a.sequence, a.id)):
            values = attributes[attribute]
            if len(values) < 2 and sum(values.values()) == len(templates):
                continue  # one value shared by everything filters nothing
            facets.append({
                "id": attribute.id,
                "name": attribute.name,
                "display_type": attribute.display_type,
                "values": [
                    {"id": value.id, "name": value.name, "html_color": value.html_color or "", "count": count}
                    for value, count in sorted(values.items(), key=lambda item: (item[0].sequence, item[0].id))
                ],
            })
        amounts = [price["price_reduce"] for price in prices.values() if "price_reduce" in price]
        return {
            "attributes": facets,
            "price": {"min": min(amounts), "max": max(amounts)} if amounts else None,
        }

    @shop_route("products")
    def products(self, data):
        Template = request.env["product.template"]
        domain = self._search_domain(data)
        sort = data.get("sort") if data.get("sort") in SORTS else "featured"
        offset = max(0, _int(data.get("offset")))
        limit = max(1, min(_int(data.get("limit"), PAGE_SIZE), 60))
        min_price, max_price = _num(data.get("min_price")), _num(data.get("max_price"))
        in_stock = bool(data.get("in_stock"))
        show_prices = self._access()["show_prices"]
        needs_prices = show_prices and (min_price or max_price or SORTS[sort] is None or offset == 0)
        python_side = bool(in_stock or (show_prices and (min_price or max_price or SORTS[sort] is None)))

        result = {}
        if python_side or offset == 0:
            candidates = Template.search(domain, order=SORTS[sort] or SORTS["featured"], limit=MAX_CANDIDATES)
            prices = self._prices(candidates) if needs_prices else {}
            if offset == 0:
                result["facets"] = self._facets(candidates, prices) if data.get("with_facets", True) else None
            if python_side:
                def price_of(template):
                    return prices.get(template.id, {}).get("price_reduce", 0.0)

                filtered = candidates
                if min_price:
                    filtered = filtered.filtered(lambda t: price_of(t) >= min_price)
                if max_price:
                    filtered = filtered.filtered(lambda t: price_of(t) <= max_price)
                if in_stock:
                    filtered = filtered.filtered(self._in_stock)
                if sort in ("price_asc", "price_desc"):
                    filtered = filtered.sorted(price_of, reverse=sort == "price_desc")
                elif sort == "discount":
                    def discount_of(template):
                        price = prices.get(template.id, {})
                        base = price.get("base_price") or 0.0
                        return (base - price.get("price_reduce", 0.0)) / base if base else 0.0
                    filtered = filtered.sorted(discount_of, reverse=True)
                page = filtered[offset:offset + limit]
                result.update(total=len(filtered), items=self._cards(page, prices))
                return result
        total = Template.search_count(domain)
        page = Template.search(domain, order=SORTS[sort], offset=offset, limit=limit)
        result.update(total=total, items=self._cards(page))
        return result

    # ── product detail ────────────────────────────────────────────────────────
    def _combination_payload(self, template, combination=None, product_id=False):
        info = template._get_combination_info(
            combination=combination or False, product_id=product_id or False, add_qty=1,
        )
        show_prices = self._access()["show_prices"]
        product = request.env["product.product"].browse(info.get("product_id") or False)
        images = []
        if product:
            for image in product._get_images():
                if image._name == "product.product" and image == product and not product.image_variant_1920:
                    continue
                if image._name in PRODUCT_IMAGE_MODELS and image.image_128:
                    images.append(self._image_url(image, 1024))
        free_qty = info.get("free_qty")
        if free_qty is None and product and product.sudo().is_storable:
            free_qty = product.sudo().free_qty
        return {
            "product_id": info.get("product_id") or False,
            "display_name": info.get("display_name"),
            "possible": bool(info.get("is_combination_possible", True)),
            "price": info.get("price") if show_prices else None,
            "list_price": info.get("list_price") if show_prices else None,
            "has_discounted_price": bool(info.get("has_discounted_price")) and show_prices,
            "free_qty": free_qty if free_qty is not None else None,
            "allow_out_of_stock": bool(info.get("allow_out_of_stock_order", True)),
            "out_of_stock_message": html2plaintext(info.get("out_of_stock_message") or "") or "",
            "images": images,
            "can_add": bool(product) and product._is_add_to_cart_allowed() and self._access()["can_order"],
        }

    def _variant_payload(self, template):
        lines = template.valid_product_template_attribute_line_ids.filtered(
            lambda line: line.attribute_id.create_variant != "no_variant"
        )
        attributes = [
            {
                "id": line.attribute_id.id,
                "name": line.attribute_id.name,
                "display_type": line.attribute_id.display_type,
                "values": [
                    {
                        "id": ptav.id,
                        "name": ptav.name,
                        "html_color": ptav.html_color or "",
                        "price_extra": ptav.price_extra if self._access()["show_prices"] else 0,
                    }
                    for ptav in line.product_template_value_ids._only_active()
                ],
            }
            for line in lines
        ]
        variants = []
        for product in template.product_variant_ids:
            variants.append({
                "product_id": product.id,
                "ptav_ids": product.product_template_attribute_value_ids.ids,
                "free_qty": product.sudo().free_qty if product.sudo().is_storable else None,
            })
        first = template._get_first_possible_combination()
        return {"attributes": attributes, "variants": variants, "default_ptav_ids": first.ids}

    def _set_selector_payload(self, template):
        selector = template.sudo().cc_textile_set_id._cc_textile_get_website_selector_data()
        if not self._access()["show_prices"]:
            for option in selector.get("options", []):
                option["extra_price"] = option["final_price"] = None
        for option in selector.get("options", []):
            option_tmpl = request.env["product.template"].sudo().browse(option.get("product_tmpl_id"))
            option["image"] = self._template_image_url(option_tmpl, 512) if option_tmpl else False
        return selector

    def _bundle_payload(self, template):
        kit = template.sudo().cc_textile_bundle_id
        components = kit._cc_textile_component_payload(request.website.currency_id)
        if not self._access()["show_prices"]:
            for component in components:
                component["price_unit"] = component["price_unit_display"] = None
        return {
            "kind": kit.kind,
            "pieces": kit._cc_textile_piece_count() if kit.kind == "bundle" else kit._cc_textile_set_count(),
            "matrix": kit._cc_textile_get_website_matrix_data() or None,
            "components": components,
        }

    def _family_payload(self, template):
        rows = template._cc_textile_get_design_family_rows() if hasattr(template, "_cc_textile_get_design_family_rows") else []
        return [
            {
                "kind": row["kind"],
                "heading": str(row["heading"]),
                "current_label": row["current_label"],
                "members": [
                    {
                        "product_tmpl_id": member["product_tmpl_id"],
                        "name": member["name"],
                        "label": member["label"],
                        "swatch": member["swatch"],
                        "is_current": member["is_current"],
                        "image": self._image_url(member["image_holder"], 256) if member["image_holder"] else False,
                    }
                    for member in row["members"]
                ],
            }
            for row in rows
        ]

    @shop_route("product")
    def product(self, data):
        template = self._visible_template(data.get("product_tmpl_id"))
        sudo = template.sudo()
        kind = self._kind(template)
        access = self._access()
        images = [self._template_image_url(template, 1024)] if (sudo.image_128 or sudo.product_template_image_ids) else []
        images += [self._image_url(image, 1024) for image in sudo.product_template_image_ids if image.image_128]
        images = list(dict.fromkeys(filter(None, images)))
        highlights = [
            {"name": line.attribute_id.name, "value": ", ".join(line.value_ids.mapped("name"))}
            for line in sudo.attribute_line_ids
            if len(line.value_ids) == 1 or line.attribute_id.create_variant == "no_variant"
        ]
        payload = {
            "card": self._cards(template)[0],
            "images": images,
            "description": html2plaintext(sudo.description_ecommerce or "") if sudo.description_ecommerce else (sudo.description_sale or ""),
            "highlights": highlights,
            "categories": [{"id": c.id, "name": c.name} for c in sudo.public_categ_ids],
            "kind": kind,
            "family": self._family_payload(template),
            "access": access,
            "trial_notice": request.website.cc_textile_trial_notice() if access["is_trial"] else "",
        }
        if kind == "variant":
            payload["variants"] = self._variant_payload(template)
            payload["combination"] = self._combination_payload(
                template, combination=template._get_first_possible_combination(),
            )
        elif kind == "set_selector":
            payload["set"] = self._set_selector_payload(template)
            payload["combination"] = self._combination_payload(template, product_id=sudo.product_variant_id.id)
        elif kind == "combo":
            payload["combination"] = self._combination_payload(template, product_id=sudo.product_variant_id.id)
            payload["combination"]["can_add"] = False
            payload["unsupported"] = _("This combo can be ordered on the website.")
        else:
            if kind in ("bundle", "set"):
                payload["bundle"] = self._bundle_payload(template)
            payload["combination"] = self._combination_payload(template, product_id=sudo.product_variant_id.id)
        related = (sudo.alternative_product_ids | sudo.accessory_product_ids.product_tmpl_id)
        if not related and sudo.public_categ_ids:
            related = request.env["product.template"].search(
                Domain.AND([self._listing_domain(), [("public_categ_ids", "in", sudo.public_categ_ids[:1].ids),
                                                    ("id", "!=", template.id)]]), limit=10,
            )
        related = request.env["product.template"].search(
            Domain.AND([self._listing_domain(), [("id", "in", related.ids)]]), limit=10,
        )
        payload["related"] = self._cards(related)
        return payload

    @shop_route("product/combination")
    def product_combination(self, data):
        template = self._visible_template(data.get("product_tmpl_id"))
        combination = request.env["product.template.attribute.value"].browse(
            [_int(ptav) for ptav in (data.get("ptav_ids") or []) if _int(ptav)]
        ).exists().filtered(lambda ptav: ptav.product_tmpl_id == template)
        # The app only sends the attributes it shows; complete single-value and
        # no-variant lines (e.g. Fabric) the way the website form does.
        combination = template._get_first_possible_combination(necessary_values=combination) or combination
        return self._combination_payload(template, combination=combination)

    # ── cart ──────────────────────────────────────────────────────────────────
    def _require_can_order(self):
        access = self._access()
        if access["is_trial"]:
            raise ShopError(request.website.cc_textile_trial_notice(), "trial")
        if access["is_agent"]:
            raise ShopError(_("Agent accounts can browse but not order."), "agent")
        if not access["can_order"]:
            raise ShopError(_("Ordering is not enabled for your account."), "no_access")

    def _line_payload(self, line, show_prices, tax_included):
        product = line.product_id
        price = line.price_reduce_taxinc if tax_included else line.price_reduce_taxexcl
        return {
            "id": line.id,
            "product_id": product.id,
            "product_tmpl_id": product.product_tmpl_id.id,
            "name": product.with_context(display_default_code=False).display_name,
            # Kit lines list their pieces with catalogue prices ("2 x Kurti @ 449");
            # keep the pieces, drop the prices -- they are not what the customer pays.
            "description": "\n".join(
                part.split(" @ ")[0] for part in (line.name or "").split("\n")[1:] if part.strip()
            ),
            "quantity": line.product_uom_qty,
            "price_unit": price if show_prices else None,
            "subtotal": (line.price_total if tax_included else line.price_subtotal) if show_prices else None,
            "image": self._template_image_url(product.product_tmpl_id, 256),
            "wm": self._wm_label(product.product_tmpl_id),
            "warning": line.shop_warning or "",
            "children": [
                {"name": child.product_id.with_context(display_default_code=False).display_name,
                 "quantity": child.product_uom_qty}
                for child in line.linked_line_ids
            ],
        }

    def _cart_payload(self):
        order = request.cart
        website = request.website
        show_prices = self._access()["show_prices"]
        tax_included = website.show_line_subtotals_tax_selection == "tax_included"
        if not order:
            return {"order_id": False, "lines": [], "quantity": 0, "amount_untaxed": 0.0, "amount_tax": 0.0,
                    "amount_total": 0.0, "min_order_amount": website.cc_textile_min_order_amount or 0.0,
                    "min_order_shortfall": 0.0, "ready": False}
        lines = order.website_order_line.filtered(lambda line: not line.linked_line_id)
        shortfall = order._cc_textile_min_order_shortfall()
        return {
            "order_id": order.id,
            "name": order.name,
            "lines": [self._line_payload(line, show_prices, tax_included) for line in lines],
            "quantity": order.cart_quantity,
            "amount_untaxed": order.amount_untaxed,
            "amount_tax": order.amount_tax,
            "amount_total": order.amount_total,
            "min_order_amount": website.cc_textile_min_order_amount or 0.0,
            "min_order_shortfall": shortfall or 0.0,
            "ready": bool(order.website_order_line) and order._is_cart_ready(),
        }

    @shop_route("cart")
    def cart(self, data):
        return self._cart_payload()

    @shop_route("cart/add")
    def cart_add(self, data):
        self._require_can_order()
        template = self._visible_template(data.get("product_tmpl_id"))
        quantity = max(1, _int(data.get("quantity"), 1))
        kind = self._kind(template)
        linked = None
        product_id = _int(data.get("product_id")) or template.product_variant_id.id
        if kind == "combo":
            raise ShopError(_("This combo can be ordered on the website."), "unsupported")
        if kind == "set_selector":
            option = request.env["cc.textile.set.option"].sudo().browse(_int(data.get("set_option_id"))).exists()
            textile_set = template.sudo().cc_textile_set_id
            if not option or option.set_id != textile_set:
                raise ShopError(_("Choose a colour / size first."), "choose_option")
            combo_item = textile_set.combo_id.combo_item_ids.filtered(lambda item: item.product_id == option.product_id)[:1]
            if not combo_item:
                raise ShopError(_("This option is no longer available."), "unavailable")
            product_id = template.product_variant_id.id
            linked = [{
                "product_id": option.product_id.id,
                "product_template_id": option.product_tmpl_id.id,
                "parent_product_template_id": template.id,
                "quantity": quantity,
                "combo_item_id": combo_item.id,
                "no_variant_attribute_value_ids": [],
                "product_custom_attribute_values": [],
            }]
        product = request.env["product.product"].browse(product_id).exists()
        if not product or product.product_tmpl_id != template:
            raise ShopError(_("Choose an available option first."), "choose_option")
        result = self._endpoint("/shop/cart/add")(
            product_template_id=template.id,
            product_id=product.id,
            quantity=quantity,
            linked_products=linked,
        )
        warning = (result.get("notification_info") or {}).get("warning") or ""
        if not result.get("quantity"):
            raise ShopError(warning or _("This product is out of stock."), "unavailable")
        return {"added": result.get("quantity"), "warning": warning, "cart": self._cart_payload()}

    @shop_route("cart/update")
    def cart_update(self, data):
        self._require_can_order()
        order = request.cart
        line = order.order_line.filtered(lambda l: l.id == _int(data.get("line_id"))) if order else None
        if not line:
            raise ShopError(_("This item is no longer in your bag."), "not_found")
        values = order._cart_update_line_quantity(line.id, max(0, _int(data.get("quantity"))))
        return {"warning": values.get("warning") or "", "cart": self._cart_payload()}

    # ── checkout ──────────────────────────────────────────────────────────────
    def _address(self, partner):
        partner = partner.sudo()
        return {
            "id": partner.id,
            "name": partner.name or "",
            "lines": [line for line in (partner.contact_address or "").split("\n") if line.strip()],
            "phone": partner.phone or "",
        }

    def _ensure_delivery(self, order, method_id=None):
        """Pick the delivery method the way /shop/checkout does (current, the
        customer's default, else the first available) -- or the one chosen in
        the app -- and return the choices."""
        if not order._has_deliverable_products():
            return []
        available = order._get_delivery_methods()
        chosen = available.filtered(lambda method: method.id == _int(method_id))[:1] if method_id else None
        method = chosen or order._get_preferred_delivery_method(available)
        if method:
            rate = method.rate_shipment(order)
            if chosen or not order.carrier_id or not rate.get("success") or order.amount_delivery != rate["price"]:
                order._set_delivery_method(method, rate=rate)
        show_prices = self._access()["show_prices"]
        return [
            {
                "id": dm.id,
                "name": dm.name,
                "selected": dm == order.carrier_id,
                "price": order.amount_delivery if show_prices and dm == order.carrier_id else None,
                "description": html2plaintext(dm.website_description or "") if getattr(dm, "website_description", False) else "",
            }
            for dm in available
        ]

    @shop_route("checkout")
    def checkout(self, data):
        self._require_can_order()
        order = request.cart
        if not order or not order.website_order_line:
            raise ShopError(_("Your bag is empty."), "empty")
        delivery_methods = self._ensure_delivery(order, data.get("delivery_method_id"))
        controller = self._controller("/shop/order/confirm")
        address_issue = bool(controller._check_cart_and_addresses(order))
        partner = order.partner_id.sudo()
        errors = [{"title": str(title), "message": str(message)} for title, message in controller._get_shop_payment_errors(order)]
        return {
            "cart": self._cart_payload(),
            "billing": self._address(order.partner_invoice_id),
            "shipping": self._address(order.partner_shipping_id),
            "address_incomplete": address_issue,
            "tax_identity": partner._cc_textile_get_tax_identity() or False,
            "needs_pan": not partner._cc_textile_get_tax_identity(),
            "transport_partner_name": order.cc_textile_transport_partner_name
            or partner.commercial_partner_id.cc_textile_transport_partner_name or "",
            "order_now": bool(request.website.cc_textile_order_without_payment),
            "delivery_methods": delivery_methods,
            "errors": errors,
        }

    @shop_route("checkout/confirm")
    def checkout_confirm(self, data):
        """Confirm through the website's own /shop/order/confirm, so Order Now
        (pending approval + reservation + notifications), the PAN/GST gate,
        the transport partner and the minimum order all apply as on the web."""
        self._require_can_order()
        order = request.cart
        if not order or not order.website_order_line:
            raise ShopError(_("Your bag is empty."), "empty")
        if not request.website.cc_textile_order_without_payment:
            raise ShopError(_("Online payment is required for this shop. Please order on the website."), "payment_required")
        if self._controller("/shop/order/confirm")._check_cart_and_addresses(order):
            raise ShopError(_("Please complete your business details and address first."), "address")
        self._ensure_delivery(order, data.get("delivery_method_id"))
        post = {"cc_textile_transport_partner_name": (data.get("transport_partner_name") or "").strip()}
        if data.get("pan_number"):
            post["cc_textile_pan_number"] = data["pan_number"].strip().upper()
        if data.get("pan_image"):
            raw = data["pan_image"].split(",", 1)[-1]
            try:
                post["cc_textile_pan_image"] = io.BytesIO(base64.b64decode(raw, validate=True))
            except (binascii.Error, ValueError):
                raise ShopError(_("The PAN card photo could not be read."), "invalid") from None
        order_id = order.id
        response = self._endpoint("/shop/order/confirm")(**post)
        location = urlparse(response.headers.get("Location") or "") if hasattr(response, "headers") else None
        path = location.path if location else ""
        if path.endswith("/shop/payment") and location.query:
            message = parse_qs(location.query).get("cc_textile_pan_error", [""])[0]
            raise ShopError(unquote_plus(message) or _("Please check your PAN details."), "pan")
        confirmed = request.env["sale.order"].sudo().browse(order_id)
        if not path.endswith("/shop/confirmation") or confirmed.cc_textile_order_now_approval_state != "pending":
            raise ShopError(_("Your order could not be placed. Please review your bag."), "not_confirmed")
        return {"order_id": confirmed.id, "name": confirmed.name, "amount_total": confirmed.amount_total}

    # ── orders ────────────────────────────────────────────────────────────────
    def _orders_domain(self):
        commercial = request.env.user.partner_id.commercial_partner_id
        return Domain.AND([
            [("partner_id", "child_of", commercial.id)],
            Domain.OR([
                [("state", "=", "sale")],
                [("state", "=", "cancel")],
                [("cc_textile_order_now_requires_approval", "=", True)],
            ]),
        ])

    def _order_status(self, order):
        approval = order.cc_textile_order_now_approval_state
        if order.state == "cancel" or approval == "rejected":
            return {"code": "rejected" if approval == "rejected" else "cancelled",
                    "label": _("Rejected") if approval == "rejected" else _("Cancelled"), "tone": "danger"}
        if approval == "pending" and order.state != "sale":
            return {"code": "pending", "label": _("Waiting for approval"), "tone": "warning"}
        delivery = getattr(order, "delivery_status", False)
        if delivery == "full":
            return {"code": "delivered", "label": _("Dispatched"), "tone": "success"}
        if delivery in ("partial", "started"):
            return {"code": "partial", "label": _("Partly dispatched"), "tone": "info"}
        return {"code": "confirmed", "label": _("Confirmed"), "tone": "info"}

    def _item_lines(self, order):
        """What the customer ordered: no section/note, kit-component or delivery lines."""
        return order.order_line.filtered(
            lambda l: l.product_id and not l.linked_line_id and not l.display_type and not l.is_delivery
        )

    def _order_summary(self, order):
        items = self._item_lines(order)
        first = items[:1]
        return {
            "id": order.id,
            "name": order.name,
            "date": fields.Datetime.to_string(order.date_order),
            "amount_total": order.amount_total if self._access()["show_prices"] else None,
            "quantity": sum(items.mapped("product_uom_qty")),
            "status": self._order_status(order),
            "image": self._template_image_url(first.product_id.product_tmpl_id, 256) if first else False,
            "wm": self._wm_label(first.product_id.product_tmpl_id) if first else "",
        }

    @shop_route("orders", shop=False)
    def orders(self, data):
        SaleOrder = request.env["sale.order"].sudo()
        domain = self._orders_domain()
        status = data.get("status")
        if status == "pending":
            domain &= Domain([("cc_textile_order_now_approval_state", "=", "pending"), ("state", "!=", "sale")])
        elif status == "confirmed":
            domain &= Domain("state", "=", "sale")
        offset = max(0, _int(data.get("offset")))
        orders = SaleOrder.search(domain, order="date_order desc, id desc", offset=offset, limit=PAGE_SIZE)
        return {"total": SaleOrder.search_count(domain), "items": [self._order_summary(order) for order in orders]}

    @shop_route("order", shop=False)
    def order(self, data):
        order = request.env["sale.order"].sudo().search(
            self._orders_domain() & Domain("id", "=", _int(data.get("order_id"))), limit=1,
        )
        if not order:
            raise ShopError(_("Order not found."), "not_found")
        show_prices = self._access()["show_prices"]
        tax_included = request.website.show_line_subtotals_tax_selection == "tax_included"
        lines = self._item_lines(order)
        invoices = order.invoice_ids.filtered(lambda move: move.state == "posted")
        return {
            **self._order_summary(order),
            "lines": [self._line_payload(line, show_prices, tax_included) for line in lines],
            "amount_untaxed": order.amount_untaxed if show_prices else None,
            "amount_tax": order.amount_tax if show_prices else None,
            "shipping": self._address(order.partner_shipping_id),
            "transport_partner_name": order.cc_textile_transport_partner_name or "",
            "rejection_reason": order.cc_textile_order_now_rejection_reason_id.display_name or "",
            "invoices": [
                {"name": move.name, "date": fields.Date.to_string(move.invoice_date),
                 "amount_total": move.amount_total if show_prices else None,
                 "payment_state": move.payment_state}
                for move in invoices
            ],
        }

    # ── wishlist ──────────────────────────────────────────────────────────────
    @shop_route("wishlist")
    def wishlist(self, data):
        lines = request.env["product.wishlist"].sudo().search([
            ("partner_id", "=", request.env.user.partner_id.id), ("website_id", "=", request.website.id),
        ], order="create_date desc")
        ranked = list(dict.fromkeys(lines.product_id.product_tmpl_id.ids))
        visible = set(request.env["product.template"].search(
            Domain.AND([self._detail_domain(), [("id", "in", ranked)]])
        ).ids)
        templates = request.env["product.template"].browse([tid for tid in ranked if tid in visible])
        return {"items": self._cards(templates)}

    @shop_route("wishlist/toggle")
    def wishlist_toggle(self, data):
        template = self._visible_template(data.get("product_tmpl_id"))
        partner = request.env.user.partner_id
        Wishlist = request.env["product.wishlist"].sudo()
        existing = Wishlist.search([
            ("partner_id", "=", partner.id), ("website_id", "=", request.website.id),
            ("product_id.product_tmpl_id", "=", template.id),
        ])
        request._fabtoryx_wishlist_ids = None
        if existing:
            existing.unlink()
            return {"in_wishlist": False, "count": len(self._wishlist_template_ids())}
        product = template.product_variant_id
        price = self._prices(template).get(template.id, {}).get("price_reduce", template.list_price)
        Wishlist._add_to_wishlist(
            request.pricelist.id, request.website.currency_id.id, request.website.id,
            price, product.id, partner.id,
        )
        return {"in_wishlist": True, "count": len(self._wishlist_template_ids())}

    # ── images ────────────────────────────────────────────────────────────────
    def _image_allowed(self, record):
        if record._name == "product.image":
            template = record.product_tmpl_id or record.product_variant_id.product_tmpl_id
        elif record._name == "product.product":
            template = record.product_tmpl_id
        else:
            template = record
        template = template.sudo()
        if not template or not template.active:
            return False
        published = template.is_published or template.cc_textile_set_option_id or template.cc_textile_bundle_id
        return bool(published) and template.with_env(request.env)._cc_textile_is_visible_for_current_website_customer()

    def _plain_response(self, record, field, size=None):
        """The picture as Odoo stores it (pre-resized image_* fields).

        Built from memory rather than handed to Odoo's file sender: behind
        nginx that becomes an X-Accel-Redirect, which drops our CORS / cache
        headers (pictures then fail in the browser preview). These are small,
        already-resized copies, so reading them is cheap.
        """
        stream = request.env["ir.binary"]._get_image_stream_from(
            record, field, **({"width": size, "height": size} if size else {}))
        etag = '"%s"' % (stream.etag or hashlib.sha1(
            f"{record._name}:{record.id}:{field}:{size}:{record.write_date}".encode()).hexdigest()).strip('"')
        headers = [("ETag", etag), ("Cache-Control", "private, max-age=86400")]
        if request.httprequest.headers.get("If-None-Match") == etag:
            return request.make_response("", status=304, headers=headers)
        payload = watermark._stream_to_bytes(stream)
        if not payload:
            raise NotFound()
        return request.make_response(payload, headers=headers + [("Content-Type", stream.mimetype or "image/jpeg")])

    def _watermarked_response(self, record, field, size, resize):
        """Every catalogue / marketing picture, stamped for this customer."""
        partner = request.env.user.partner_id.sudo()
        website = request.website
        cache_key = ("fabtoryx", app_watermark.VERSION, request.env.cr.dbname, record._name, record.id, field, size,
                     watermark._fields_to_string(record.write_date), partner.id,
                     watermark._fields_to_string(partner.write_date))
        etag = '"%s"' % hashlib.sha1(repr(cache_key).encode()).hexdigest()
        headers = [("ETag", etag), ("Cache-Control", "private, max-age=86400")]
        if request.httprequest.headers.get("If-None-Match") == etag:
            return request.make_response("", status=304, headers=headers)
        cached = watermark._cache_get(cache_key)
        if cached is None:
            if resize:
                stream = request.env["ir.binary"]._get_image_stream_from(record, field, width=size, height=size)
            else:
                stream = watermark._get_odoo_image_stream(record, field, width=size, height=size)
            image_bytes = watermark._stream_to_bytes(stream)
            if not image_bytes:
                raise NotFound()
            cached = app_watermark.render(request.env, image_bytes, partner, website)
            watermark._cache_set(cache_key, cached)
        payload, content_type = cached
        return request.make_response(payload, headers=headers + [("Content-Type", content_type)])

    @http.route(
        f"{API}/image/<string:model>/<int:rec_id>/<int:size>",
        type="http", auth="fabtoryx_shop", website=True, multilang=False, sitemap=False,
        csrf=False, save_session=False, methods=["GET", "OPTIONS"], readonly=True,
    )
    def image(self, model, rec_id, size, **kwargs):
        """Pictures for the signed-in customer only, watermarked.

        Every product, category and banner picture carries the customer's
        name + id baked into the pixels (controllers/watermark.py), so a
        picture that leaves the app -- by any means -- points back to whoever
        let it out. Only the shop's own logo and the customer's avatar are
        served as they are.
        """
        session = request.cc_mobile_session
        if session._geo_gate():
            raise Forbidden()
        size = min(IMAGE_SIZES, key=lambda candidate: abs(candidate - size))
        baked = self._wm_mode() == "image"
        if model in PRODUCT_IMAGE_MODELS:
            record = request.env[model].sudo().browse(rec_id).exists()
            if not record or not self._image_allowed(record):
                raise NotFound()
            if not baked:
                return self._plain_response(record, "image_%s" % size)
            return self._watermarked_response(record, "image_%s" % size, size, resize=False)
        if model == "res.company" and rec_id != request.website.company_id.id:
            raise NotFound()
        if model in PLAIN_IMAGE_MODELS or (model == "res.partner" and rec_id == request.env.user.partner_id.id):
            pattern = PLAIN_IMAGE_MODELS.get(model, "image_{size}")
            field = pattern.format(size=size)
            record = request.env[model].sudo().browse(rec_id).exists()
            if not record or field not in record._fields or not record[field]:
                raise NotFound()
            resize = "{size}" not in pattern
            if model in UNMARKED_IMAGE_MODELS or not baked:
                return self._plain_response(record, field, size if resize else None)
            return self._watermarked_response(record, field, size, resize=resize)
        raise NotFound()
