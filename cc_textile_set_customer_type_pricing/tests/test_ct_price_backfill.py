from odoo.tests import TransactionCase, tagged

from odoo.addons.cc_textile_set_builder.models.cc_textile_bundle_backfill import (
    CURSOR_PARAM,
)


@tagged("post_install", "-at_install", "cc_textile_set_customer_type_pricing")
class TestCtPriceBackfill(TransactionCase):
    """One-shot seeding of list_price from managed customer-type rules."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Bundle = cls.env["cc.textile.bundle"]
        cls.retailer_type = cls.env.ref(
            "cc_textile_customer_approval.customer_type_retailer")
        cls.wholesaler_type = cls.env.ref(
            "cc_textile_customer_approval.customer_type_wholesaler")
        cls.retailer_type.pricelist_id = cls.env["product.pricelist"].create(
            {"name": "CTB Retailer"})
        cls.wholesaler_type.pricelist_id = cls.env["product.pricelist"].create(
            {"name": "CTB Wholesaler"})

    def setUp(self):
        super().setUp()
        self.Bundle._cc_textile_backfill_restart()

    def _legacy_kit(self, name, price=0.0, kind="set"):
        piece = self.env["product.template"].create({
            "name": "%s Piece" % name, "type": "consu", "is_storable": True,
        }).product_variant_id
        return self.Bundle._cc_textile_create_kit(
            name=name, price=price,
            lines=[{"product_id": piece.id, "quantity": 1, "sequence": 10}],
            kind=kind, publish=False, assign_barcode=False,
        )

    def _run(self):
        return self.Bundle._cc_textile_cron_backfill_website_categories()

    def test_zero_priced_kit_gets_the_max_managed_rule(self):
        kit = self._legacy_kit("CTB Zero Set")
        bundle = self._legacy_kit("CTB Zero Bundle", kind="bundle")
        for template, prices in (
            (kit.product_tmpl_id, (450, 390)),
            (bundle.product_tmpl_id, (1800, 1560)),
        ):
            template._cc_textile_apply_customer_type_price(
                self.retailer_type, prices[0])
            template._cc_textile_apply_customer_type_price(
                self.wholesaler_type, prices[1])

        self._run()

        self.assertEqual(kit.product_tmpl_id.list_price, 450)
        self.assertEqual(bundle.product_tmpl_id.list_price, 1800)

    def test_variant_level_wizard_rules_count_too(self):
        kit = self._legacy_kit("CTB Variant Set")
        kit.product_id._cc_textile_apply_customer_type_price(
            self.retailer_type, 520)

        self._run()

        self.assertEqual(kit.product_tmpl_id.list_price, 520)

    def test_a_price_someone_set_is_theirs(self):
        kit = self._legacy_kit("CTB Priced", price=300)
        kit.product_tmpl_id._cc_textile_apply_customer_type_price(
            self.retailer_type, 999)

        self._run()

        self.assertEqual(kit.product_tmpl_id.list_price, 300)

    def test_hand_made_unmanaged_rules_count_too(self):
        """Rules that predate the managed flag price kits just as surely."""
        kit = self._legacy_kit("CTB Hand Made")
        self.env["product.pricelist.item"].create({
            "pricelist_id": self.retailer_type.pricelist_id.id,
            "product_tmpl_id": kit.product_tmpl_id.id,
            "applied_on": "1_product",
            "compute_price": "fixed",
            "fixed_price": 480,
        })

        self._run()

        self.assertEqual(kit.product_tmpl_id.list_price, 480)

    def test_bulk_promo_and_dormant_rules_do_not_set_the_base(self):
        kit = self._legacy_kit("CTB Guarded")
        pricelist = self.retailer_type.pricelist_id
        common = {
            "pricelist_id": pricelist.id,
            "product_tmpl_id": kit.product_tmpl_id.id,
            "applied_on": "1_product",
            "compute_price": "fixed",
        }
        self.env["product.pricelist.item"].create([
            dict(common, fixed_price=900, min_quantity=10),
            dict(common, fixed_price=850,
                 date_start="2026-01-01", date_end="2026-01-31"),
            dict(common, fixed_price=410),
        ])
        dormant = self.env["product.pricelist"].create(
            {"name": "CTB Dormant", "active": False})
        self.env["product.pricelist.item"].create(
            dict(common, pricelist_id=dormant.id, fixed_price=990))

        self._run()

        self.assertEqual(
            kit.product_tmpl_id.list_price, 410,
            "bulk breaks, promo windows and inactive pricelists must not "
            "become the everyday base price",
        )

    def test_no_rules_means_nothing_to_derive(self):
        kit = self._legacy_kit("CTB Bare")

        self._run()

        self.assertEqual(kit.product_tmpl_id.list_price, 0)

    def test_foreign_currency_rules_are_not_comparable(self):
        kit = self._legacy_kit("CTB Foreign")
        foreign = self.env["res.currency"].search(
            [("id", "!=", kit.product_tmpl_id.currency_id.id)],
            limit=1, order="id",
        ) or self.env.ref("base.EUR")
        foreign.active = True
        self.retailer_type.pricelist_id.currency_id = foreign
        kit.product_tmpl_id._cc_textile_apply_customer_type_price(
            self.retailer_type, 5000)
        kit.product_tmpl_id._cc_textile_apply_customer_type_price(
            self.wholesaler_type, 400)

        self._run()

        self.assertEqual(
            kit.product_tmpl_id.list_price, 400,
            "a rule in another currency must be ignored, not win the max",
        )

    def test_phase_drains_and_the_cursor_holds(self):
        kit = self._legacy_kit("CTB Drain")
        kit.product_tmpl_id._cc_textile_apply_customer_type_price(
            self.retailer_type, 640)

        self._run()
        self.assertEqual(kit.product_tmpl_id.list_price, 640)
        self.assertEqual(self._run(), 0, "one run must leave nothing behind")

    def test_selective_restart_rewinds_only_the_price_phase(self):
        param = self.env["ir.config_parameter"].sudo()
        for phase, _runner in self.Bundle._cc_textile_backfill_phases():
            param.set_param(CURSOR_PARAM % phase, "7")

        self.Bundle._cc_textile_backfill_restart(phases=["ct_price"])

        self.assertEqual(param.get_param(CURSOR_PARAM % "ct_price"), "0")
        self.assertEqual(param.get_param(CURSOR_PARAM % "set"), "7")
        self.assertEqual(param.get_param(CURSOR_PARAM % "bundle"), "7")
        self.assertEqual(param.get_param(CURSOR_PARAM % "piece"), "7")
