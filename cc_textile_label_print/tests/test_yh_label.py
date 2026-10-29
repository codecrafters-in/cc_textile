from unittest.mock import patch

from odoo import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.cc_textile_label_print.models.product_product import (
    cc_textile_design_number,
    cc_textile_encode_price,
)

PRICE_CODE = "ZOTMFVSYEN"


@tagged("post_install", "-at_install", "cc_textile_label_print")
class TestYhLabel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.cc_textile_label_price_code = PRICE_CODE
        cls.env.company.cc_textile_label_cost_prefix = "C"
        Bundle = cls.env["cc.textile.bundle"]

        cls.size_attr = cls.env["cc.textile.bundle.composer"]._cc_textile_get_or_create_axis_attributes()[1]
        existing = {value.name: value for value in cls.size_attr.value_ids}
        cls.sizes = {}
        for sequence, name in enumerate(["CCYH-S", "CCYH-M", "CCYH-L", "CCYH-XL", "CCYH-XXL"], start=900):
            cls.sizes[name] = existing.get(name) or cls.env["product.attribute.value"].create({
                "name": name, "attribute_id": cls.size_attr.id, "sequence": sequence,
            })

        cls.kurti_tmpl = cls.env["product.template"].create({
            "name": "Kurti 1413",
            "type": "consu",
            "attribute_line_ids": [Command.create({
                "attribute_id": cls.size_attr.id,
                "value_ids": [Command.set([value.id for value in cls.sizes.values()])],
            })],
        })

        variant = cls.variant
        for product in cls.kurti_tmpl.product_variant_ids:
            product.standard_price = 100.0

        cls.sets = Bundle
        for size_name in ["CCYH-M", "CCYH-L", "CCYH-XL", "CCYH-XXL"]:
            cls.sets |= Bundle._cc_textile_create_kit(
                name="Set 1413 %s" % size_name, price=250.0, kind="set",
                lines=[{"product_id": variant(size_name).id, "quantity": 1}],
            )
        cls.bundle = Bundle._cc_textile_create_kit(
            name="Design 1413 — CCYH-M, CCYH-L — GAJRI, RUST ORANGE (copy)", price=1000.0, kind="bundle",
            lines=[{"product_id": kit.product_id.id, "quantity": 1} for kit in cls.sets],
        )
        cls.bundle_product = cls.bundle.product_id

        cls.bundle_root = cls.env.ref("cc_textile_set_builder.cc_textile_bundle_public_category")
        cls.child_categ = cls.env["product.public.category"].create({
            "name": "3 Piece", "parent_id": cls.bundle_root.id,
        })

        cls.wholesaler = cls.env.ref("cc_textile_customer_approval.customer_type_wholesaler")
        cls.retailer = cls.env.ref("cc_textile_customer_approval.customer_type_retailer")
        (cls.wholesaler | cls.retailer).write({"active": True})
        other_types = cls.env["cc.textile.customer.type"].search([
            ("id", "not in", (cls.wholesaler | cls.retailer).ids),
        ])
        other_types.write({"cc_textile_label_prefix": False})
        cls.wholesaler.write({
            "cc_textile_label_prefix": "W", "cc_textile_label_sequence": 1,
            "pricelist_id": cls.env["product.pricelist"].create({"name": "CCYH Wholesale"}).id,
        })
        cls.retailer.write({
            "cc_textile_label_prefix": "R", "cc_textile_label_sequence": 2,
            "pricelist_id": cls.env["product.pricelist"].create({"name": "CCYH Retail"}).id,
        })

    @classmethod
    def variant(cls, size_name):
        return cls.kurti_tmpl.product_variant_ids.filtered(
            lambda product: product.product_template_attribute_value_ids.product_attribute_value_id
            == cls.sizes[size_name]
        )

    def _set_price(self, customer_type, product, price):
        product._cc_textile_apply_customer_type_price(customer_type, price)

    # ---------------------------------------------------------------- helpers
    def test_encode_price(self):
        self.assertEqual(cc_textile_encode_price(123, PRICE_CODE), "OTM")
        self.assertEqual(cc_textile_encode_price(200, PRICE_CODE), "TZZ")
        self.assertEqual(cc_textile_encode_price(1000, PRICE_CODE), "OZZZ")
        self.assertEqual(cc_textile_encode_price(249.6, PRICE_CODE), "TVZ")
        for missing in (None, 0, 0.0):
            code = cc_textile_encode_price(missing, PRICE_CODE)
            self.assertEqual(len(code), 3)
            self.assertFalse(set(code) & set(PRICE_CODE), "missing price must not decode")

    def test_design_number(self):
        self.assertEqual(
            cc_textile_design_number("Design 1214 — XL — GAJRI, BOTTLE GREEN, SKY BLUE, RUST ORANGE (copy)"),
            "1214",
        )
        self.assertEqual(cc_textile_design_number("Kurti 1225 Red"), "1225")
        self.assertEqual(cc_textile_design_number("Plain Dupatta"), "")

    # ---------------------------------------------------------------- heading
    def test_heading_child_category(self):
        self.bundle_product.product_tmpl_id.public_categ_ids = [
            Command.set((self.bundle_root | self.child_categ).ids)
        ]
        self.assertEqual(self.bundle_product._cc_textile_label_heading(), "3 Piece - 1413")

    def test_heading_root_only(self):
        self.bundle_product.product_tmpl_id.public_categ_ids = [Command.set(self.bundle_root.ids)]
        self.assertEqual(
            self.bundle_product._cc_textile_label_heading(), "%s - 1413" % self.bundle_root.name,
        )

    def test_heading_no_category_no_design(self):
        product = self.env["product.product"].create({"name": "Plain Dupatta (copy)"})
        self.assertEqual(product._cc_textile_label_heading(), "Plain Dupatta")

    # ---------------------------------------------------------------- sizes
    def test_size_range(self):
        self.assertEqual(self.bundle_product._cc_textile_label_size_text(), "CCYH-M to CCYH-XXL")

    def test_size_list_with_gap(self):
        Bundle = self.env["cc.textile.bundle"]
        gap_set = Bundle._cc_textile_create_kit(
            name="Set 1414", price=0.0, kind="set",
            lines=[{"product_id": self.variant(name).id, "quantity": 1}
                   for name in ("CCYH-S", "CCYH-M", "CCYH-XL")],
        )
        self.assertEqual(gap_set.product_id._cc_textile_label_size_text(), "CCYH-S, CCYH-M, CCYH-XL")

    def test_single_size(self):
        self.assertEqual(self.variant("CCYH-XL")._cc_textile_label_size_text(), "CCYH-XL")

    # ---------------------------------------------------------------- prices
    def test_bundle_prices_are_per_set(self):
        self._set_price(self.wholesaler, self.bundle_product, 1000.0)
        self._set_price(self.retailer, self.bundle_product, 1200.0)
        # 4 sets; cost = 4 kurtis x 100 = 400 -> 100 per set.
        self.assertEqual(self.bundle_product._cc_textile_label_price_codes(), ["WTVZ", "RMZZ", "COZZ"])

    def test_missing_pricelist_prints_random_letters(self):
        self.retailer.pricelist_id = False
        codes = self.bundle_product._cc_textile_label_price_codes()
        self.assertEqual(len(codes), 3)
        self.assertTrue(codes[1].startswith("R"))
        self.assertFalse(set(codes[1][1:]) & set(PRICE_CODE))

    def test_sale_price_text(self):
        currency = self.bundle_product.currency_id
        self.bundle_product.lst_price = 2200.0
        text = self.bundle_product._cc_textile_label_sale_price_text()
        self.assertIn(currency.symbol, text)
        self.assertIn("2,200", text)
        self.assertNotIn("2,200.00", text, "whole prices print without decimals")
        self.bundle_product.lst_price = 2200.5
        self.assertIn("2,200.50", self.bundle_product._cc_textile_label_sale_price_text())

    def test_piece_prices_follow_the_website(self):
        # 4 pieces at 2,600 a set: 650 a piece, as the shop shows it.
        self.bundle_product.lst_price = 2600.0
        per_piece, pack = self.bundle_product._cc_textile_label_piece_prices()
        self.assertEqual(per_piece, "650")
        self.assertTrue(pack.startswith("4 pcs/set - "))
        self.assertIn("2,600", pack)
        # Paise round up to the next rupee: 2,610 / 4 = 652.50 -> 653.
        self.bundle_product.lst_price = 2610.0
        self.assertEqual(self.bundle_product._cc_textile_label_piece_prices()[0], "653")
        self.bundle_product.lst_price = 3973.32
        per_piece, pack = self.bundle_product._cc_textile_label_piece_prices()
        self.assertEqual(per_piece, "994")
        self.assertIn("3,974", pack)
        # A single piece has no set line.
        single = self.variant("CCYH-M")
        single.lst_price = 400.0
        self.assertEqual(single._cc_textile_label_piece_prices(), ("400", ""))

    def test_qr_label_brand_and_design(self):
        self.child_categ.product_tmpl_ids = [Command.link(self.bundle_product.product_tmpl_id.id)]
        self.env.company.cc_textile_label_title = False
        values = self.bundle_product._cc_textile_label_values()
        self.assertEqual((values["design"], values["kind"]), ("1413", "3 Piece"))
        self.assertEqual(values["brand"], self.env.company.name)
        self.env.company.cc_textile_label_title = "YH"
        self.assertEqual(self.bundle_product._cc_textile_label_values()["brand"], "YH")

    def test_label_settings_follow_the_selected_company(self):
        first = self.env.company
        second = self.env["res.company"].create({
            "name": "Second Shop", "cc_textile_label_title": "SS",
            "cc_textile_label_price_code": "ABCDEFGHIJ", "cc_textile_label_cost_prefix": "K",
        })
        first.cc_textile_label_title = "YH"
        self.bundle_product.company_id = first
        self.env.user.company_ids = [Command.link(second.id)]
        cases = (([first], "YH", "C"), ([second], "SS", "K"), ([second, first], "SS", "K"), ([first, second], "YH", "C"))
        for selected, brand, prefix in cases:
            product = self.bundle_product.with_context(allowed_company_ids=[c.id for c in selected])
            self.assertEqual(product._cc_textile_label_values()["brand"], brand)
            code = product._cc_textile_label_price_codes()[-1]
            self.assertTrue(code.startswith(prefix))
            # Cost is per company; without one the code is random letters.
            cost = product._cc_textile_label_prices()[-1][1]
            if cost:
                self.assertEqual(code[len(prefix):], cc_textile_encode_price(cost, selected[0].cc_textile_label_price_code))

    # ---------------------------------------------------------------- report
    def test_report_renders_both_formats(self):
        self.bundle_product.barcode = "CCYH1413TEST"
        self.bundle_product.lst_price = 2200.0
        self.env.company.cc_textile_label_title = "YH"
        price_text = self.bundle_product._cc_textile_label_sale_price_text()
        for print_format in ("yh_qr", "yh_barcode", "yh_qr_price", "yh_barcode_price"):
            wizard = self.env["product.label.layout"].create({
                "product_tmpl_ids": [Command.set(self.bundle_product.product_tmpl_id.ids)],
                "print_format": print_format,
                "custom_quantity": 3,
            })
            xml_id, data = wizard._prepare_report_data()
            self.assertEqual(data["active_model"], "product.product")
            # Simulate the JSON round-trip of report data through the client.
            data["quantity_by_product"] = {str(k): v for k, v in data["quantity_by_product"].items()}
            report = self.env.ref(xml_id)
            # The image itself needs reportlab's PNG renderer, which isn't
            # needed to check the label layout.
            with patch.object(type(self.env["ir.actions.report"]), "barcode", return_value=b"png") as barcode:
                html = report._render_qweb_html(report.report_name, [], data=data)[0].decode()
            self.assertEqual(barcode.call_args[0][:2], ("QR" if "qr" in print_format else "Code128", "CCYH1413TEST"))
            self.assertEqual(html.count('class="o_yh_label '), 3)
            self.assertEqual(html.count('class="o_yh_sheet"'), 2)
            # The barcode is only encoded in the QR / bars, never printed as text;
            # the coded prices take its place under the code.
            self.assertNotIn(">CCYH1413TEST<", html)
            self.assertIn('o_yh_price_text', html)
            if "qr" in print_format:
                # Brand, big design number, sizes beside the QR.
                self.assertIn('o_yhq_design', html)
                self.assertIn(">1413<", html)
                self.assertIn(">YH<", html)
                self.assertIn(">CCYH-M to CCYH-XXL<", html)
                if print_format.endswith("_price"):
                    self.assertIn(">550/pcs<", html)
                    self.assertIn("4 pcs/set - %s" % price_text, html)
                else:
                    self.assertNotIn("/pcs", html)
            else:
                self.assertIn("Size : CCYH-M to CCYH-XXL", html)
                if print_format.endswith("_price"):
                    self.assertIn("Price : %s" % price_text, html)
                else:
                    self.assertNotIn('class="o_yh_sale_price', html)
            # What wkhtmltopdf actually receives: the labels must sit in a
            # .article so they are re-rendered in web.minimal_layout, which
            # declares UTF-8 -- otherwise "₹" prints as "â‚¹Â".
            bodies = report._prepare_html(html, report_model=report.model)[0]
            self.assertEqual(len(bodies), 1)
            self.assertIn('<meta charset="utf-8"', bodies[0])
            self.assertIn('class="o_yh_label ', bodies[0])
