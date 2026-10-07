import base64
import io
import json

from PIL import Image

from odoo import Command
from odoo.tests import HttpCase

SURAT = {"lat": 21.1702, "lng": 72.8311, "region": "Gujarat", "city": "Surat"}
MUMBAI = {"lat": 19.0760, "lng": 72.8777, "region": "Maharashtra", "city": "Mumbai"}

GJ_PHONE = "9000012345"
MH_PHONE = "9000054321"
DEV_CODE = "424242"


def picture(colour="#B7410E", size=(300, 400)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format="PNG")
    return base64.b64encode(out.getvalue())


class MobileShopCase(HttpCase):
    """A small, self-contained shop: one website set up for Order Now, a
    Gujarat wholesaler (15% off, fenced) and a Maharashtra retailer (list
    price, unfenced), and a test category holding a variant kurti, a simple
    dupatta, a sold-out top, a bundle and a product only retailers may see.

    Everything the tests look at is scoped to the test category so products
    already in the database never change the counts.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        ICP = env["ir.config_parameter"].sudo()
        ICP.set_param("cc_textile_whatsapp_login.enabled", "True")
        ICP.set_param("cc_textile_whatsapp_login.resend_cooldown_seconds", "0")
        ICP.set_param("cc_textile_mobile_shop.dev_fixed_code", DEV_CODE)
        for key in ("require_location_for_all", "single_device", "block_mock_location", "geo_max_age_minutes",
                    "cors_origins"):
            ICP.set_param("cc_textile_mobile_shop.%s" % key, False)

        cls.website = env["website"].get_current_website()
        cls.website.write({
            "cc_textile_order_without_payment": True,
            "cc_textile_min_order_amount": 1500,
            "cc_textile_watermark_enabled": True,
            "cc_textile_watermark_mode": "style",
        })
        cls.gujarat = env.ref("base.state_in_gj")
        cls.maharashtra = env.ref("base.state_in_mh")
        cls.india = env.ref("base.in")
        env.ref("cc_textile_mobile_shop.geo_fence_gujarat").active = True

        Pricelist = env["product.pricelist"].with_context(active_test=False)
        currency = cls.website.currency_id
        cls.type_wholesaler = env.ref("cc_textile_customer_approval.customer_type_wholesaler")
        cls.type_retailer = env.ref("cc_textile_customer_approval.customer_type_retailer")
        cls.type_wholesaler.pricelist_id = Pricelist.create({
            "name": "Mobile Test Wholesale",
            "currency_id": currency.id,
            "item_ids": [Command.create({"applied_on": "3_global", "compute_price": "percentage", "percent_price": 15})],
        })
        cls.type_retailer.pricelist_id = Pricelist.create({"name": "Mobile Test Retail", "currency_id": currency.id})
        all_types = env["cc.textile.customer.type"].search([])

        cls.gj_customer = cls._customer("GJ Mobile Customer", "GJ Mobile Shop", GJ_PHONE, cls.gujarat, cls.type_wholesaler, "wholesaler")
        cls.mh_customer = cls._customer("MH Mobile Customer", "MH Mobile Shop", MH_PHONE, cls.maharashtra, cls.type_retailer, "retailer")

        cls.category = env["product.public.category"].create({"name": "ZQ Mobile Test Category"})
        Attr = env["product.attribute"]
        cls.colour = Attr.create({"name": "ZQ Colour", "display_type": "color", "create_variant": "always"})
        cls.size = Attr.create({"name": "ZQ Size", "display_type": "pills", "create_variant": "always"})
        cls.fabric = Attr.create({"name": "ZQ Fabric", "display_type": "radio", "create_variant": "no_variant"})
        Value = env["product.attribute.value"]
        cls.rust = Value.create({"attribute_id": cls.colour.id, "name": "Rust", "html_color": "#B7410E"})
        cls.teal = Value.create({"attribute_id": cls.colour.id, "name": "Teal", "html_color": "#0F766E"})
        cls.size_m = Value.create({"attribute_id": cls.size.id, "name": "M"})
        cls.size_l = Value.create({"attribute_id": cls.size.id, "name": "L"})
        cls.rayon = Value.create({"attribute_id": cls.fabric.id, "name": "Rayon"})

        common = {
            "sale_ok": True,
            "is_published": True,
            "website_published": True,
            "public_categ_ids": [Command.set(cls.category.ids)],
            "cc_textile_visible_customer_type_ids": [Command.set(all_types.ids)],
        }
        Template = env["product.template"]
        cls.kurti = Template.create({
            **common,
            "name": "ZQ Anarkali Kurti",
            "list_price": 1000,
            "type": "consu",
            "is_storable": True,
            "image_1920": picture(),
            "attribute_line_ids": [
                Command.create({"attribute_id": cls.colour.id, "value_ids": [Command.set((cls.rust | cls.teal).ids)]}),
                Command.create({"attribute_id": cls.size.id, "value_ids": [Command.set((cls.size_m | cls.size_l).ids)]}),
                Command.create({"attribute_id": cls.fabric.id, "value_ids": [Command.set(cls.rayon.ids)]}),
            ],
        })
        stock = env.ref("stock.stock_location_stock")
        for variant in cls.kurti.product_variant_ids:
            env["stock.quant"]._update_available_quantity(variant, stock, 50)
        cls.dupatta = Template.create({**common, "name": "ZQ Printed Dupatta", "list_price": 200, "type": "consu", "image_1920": picture("#1D4ED8")})
        cls.sold_out = Template.create({
            **common, "name": "ZQ Sold Out Top", "list_price": 500, "type": "consu",
            "is_storable": True, "allow_out_of_stock_order": False,
        })
        cls.retail_only = Template.create({
            **common, "name": "ZQ Retail Only Saree", "list_price": 700, "type": "consu",
            "image_1920": picture("#7C3AED"),
            "cc_textile_visible_customer_type_ids": [Command.set(cls.type_retailer.ids)],
        })
        rust_variants = cls.kurti.product_variant_ids.filtered(
            lambda p: cls.rust in p.product_template_attribute_value_ids.product_attribute_value_id
        )
        kit = env["cc.textile.bundle"]._cc_textile_create_kit(
            "ZQ Rust Bundle", 3000,
            [{"product_id": variant.id, "quantity": 3, "sequence": seq} for seq, variant in enumerate(rust_variants)],
            code="ZQ-BN-1", kind="bundle", public_categs=cls.category, publish=True,
        )
        cls.bundle = kit.product_tmpl_id
        cls.bundle.write({"cc_textile_visible_customer_type_ids": [Command.set(all_types.ids)], "image_1920": picture("#B45309")})
        cls.bundle_pieces = 3 * len(rust_variants)

        cls.carrier = env["delivery.carrier"].create({
            "name": "ZQ Transport (to pay)",
            "delivery_type": "fixed",
            "fixed_price": 0,
            "website_published": True,
            "product_id": env["product.product"].create({"name": "ZQ Transport", "type": "service", "sale_ok": False}).id,
        })

    @classmethod
    def _customer(cls, name, shop, phone, state, ctype, business_type):
        partner = cls.env["res.partner"].create({
            "name": name,
            "company_name": shop,
            "phone": "+91" + phone,
            "street": "12, Textile Market",
            "city": "Surat" if state == cls.gujarat else "Mumbai",
            "zip": "395002",
            "state_id": state.id,
            "country_id": cls.india.id,
            "cc_textile_business_type": business_type,
            "cc_textile_interested_product": "all",
            "cc_textile_details_submitted": True,
            "cc_textile_customer_type_id": ctype.id,
        })
        partner.with_context(cc_textile_skip_whatsapp=True).action_cc_textile_approve()
        return partner

    # ── HTTP helpers ──────────────────────────────────────────────────────────
    def _headers(self, token=None):
        headers = {"Content-Type": "application/json", "X-Odoo-Database": self.env.cr.dbname}
        if token:
            headers["Authorization"] = "Bearer " + token
        return headers

    def _post(self, path, body=None, token=None):
        res = self.url_open("/fabtoryx/shop/v1/" + path, data=json.dumps(body or {}), headers=self._headers(token))
        is_json = res.headers.get("Content-Type", "").startswith("application/json")
        return res.status_code, (res.json() if is_json else None)

    def _call(self, path, body=None, token=None):
        """POST and return ``data`` of a successful shop reply."""
        status, res = self._post(path, body, token)
        self.assertEqual(status, 200, res)
        self.assertTrue(res and res["ok"], res)
        return res["data"]

    def _refused(self, path, body=None, token=None):
        """POST and return the ``code`` of a refused shop reply."""
        status, res = self._post(path, body, token)
        self.assertEqual(status, 200, res)
        self.assertFalse(res["ok"], res)
        return res["code"]

    def _image(self, path, token=None):
        return self.url_open("/fabtoryx/shop/v1/" + path, headers=self._headers(token))

    def _age_codes(self):
        # The WhatsApp login cooldown is at least one second; age earlier codes
        # so a test may ask for several in a row.
        self.env["cc.textile.whatsapp.login.otp"].sudo().search([]).write({"last_sent_at": "2000-01-01 00:00:00"})

    def _send(self, phone, geo=None, **extra):
        self._age_codes()
        body = {"phone": phone, **extra}
        if geo is not None:
            body["geo"] = geo
        return self._post("auth/otp/send", body)[1]

    def _login(self, phone=GJ_PHONE, geo=SURAT, **send_extra):
        sent = self._send(phone, geo, **send_extra)
        self.assertTrue(sent["ok"], sent)
        _, ver = self._post("auth/otp/verify", {
            "token": sent["token"], "code": DEV_CODE, "geo": geo,
            "device": {"id": "test-device", "name": "Test phone", "platform": "android"},
        })
        self.assertTrue(ver["ok"], ver)
        return ver["token"]

    def _session(self, token):
        from ..models.mobile_session import _hash_token
        return self.env["cc.textile.mobile.session"].with_context(active_test=False).search([
            ("token_hash", "=", _hash_token(token)),
        ])

    def _ids(self, items):
        return [item["id"] for item in items]
