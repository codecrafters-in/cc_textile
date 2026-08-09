from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "cc_textile_tablet_customer_access")
class TestTabletCustomerAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Sale = cls.env["sale.order"]
        cls.pricelist = cls.env["product.pricelist"].create({"name": "Tablet Access Pricelist"})
        cls.customer_type = cls.env["cc.textile.customer.type"].create({
            "name": "Tablet Access Retailer",
            "code": "tablet_access_retailer",
            "pricelist_id": cls.pricelist.id,
        })
        cls.env["ir.config_parameter"].sudo().set_param(
            "cc_textile_trial_access.duration_minutes", "120"
        )
        cls.env["ir.config_parameter"].sudo().set_param(
            "cc_textile_trial_access.max_trials", "1"
        )
        cls.env["ir.config_parameter"].sudo().set_param(
            "cc_textile_trial_access.cooldown_days", "0"
        )
        # Granting and revoking notify over WhatsApp; keep the tests off the network.
        whatsapp = patch.object(
            type(cls.env["res.partner"]),
            "_cc_textile_send_whatsapp",
            lambda self, code, values=None: None,
        )
        whatsapp.start()
        cls.addClassCleanup(whatsapp.stop)
        cls.phone_seq = iter(range(1, 999))

    def _partner(self, name="Access Customer", phone=None):
        # A distinctive range, unique per contact: a shared number is exactly
        # what the login guard refuses, so reused numbers would fail the wrong test.
        if phone is None:
            phone = "+9198765%05d" % next(self.phone_seq)
        return self.env["res.partner"].create({
            "name": name,
            "customer_rank": 1,
            "phone": phone,
        })

    # ── website login ────────────────────────────────────────────────────────

    def test_create_portal_user_makes_a_whatsapp_login(self):
        partner = self._partner(phone="+91 98765 00001")

        payload = self.Sale.cc_textile_tablet_create_portal_user(partner.id)

        self.assertTrue(payload["login"]["exists"])
        self.assertEqual(payload["login"]["login"], "whatsapp:+919876500001")
        self.assertTrue(payload["login"]["active"])
        user = partner._cc_textile_portal_users()
        self.assertEqual(len(user), 1)
        self.assertTrue(user.has_group("base.group_portal"))
        self.assertFalse(user._is_internal())
        # Sign-in resolves the customer by sanitized number, so it has to match
        # the login that was minted.
        self.assertEqual(partner.phone_sanitized, "+919876500001")

    def test_create_portal_user_twice_reuses_the_same_login(self):
        partner = self._partner()

        self.Sale.cc_textile_tablet_create_portal_user(partner.id)
        payload = self.Sale.cc_textile_tablet_create_portal_user(partner.id)

        self.assertEqual(len(partner._cc_textile_portal_users()), 1)
        self.assertTrue(payload["login"]["exists"])

    def test_login_needs_a_number(self):
        partner = self.env["res.partner"].create({"name": "No Number", "customer_rank": 1})

        payload = self.Sale.cc_textile_tablet_customer_access(partner.id)
        self.assertFalse(payload["login"]["can_create"])
        self.assertIn("mobile number", payload["login"]["blocking_reason"])

        with self.assertRaises(UserError):
            self.Sale.cc_textile_tablet_create_portal_user(partner.id)

    def test_login_refused_when_the_number_is_another_customer(self):
        first = self._partner("First Shop", phone="+91 98765 00002")
        second = self._partner("Second Shop")
        self.Sale.cc_textile_tablet_create_portal_user(first.id)
        # A duplicate number can no longer be typed in -- cc_textile_whatsapp
        # refuses it on write -- but data from before that check can still carry
        # one, so the guard is exercised against a row written to the table
        # directly. Sign-in would refuse such a number outright, and a login
        # created on it would lock both customers out.
        self.env.cr.execute(
            "UPDATE res_partner SET phone = %s, phone_sanitized = %s WHERE id = %s",
            ("+919876500002", "+919876500002", second.id),
        )
        second.invalidate_recordset()

        access = self.Sale.cc_textile_tablet_customer_access(second.id)
        self.assertFalse(access["login"]["can_create"])
        self.assertIn("First Shop", access["login"]["blocking_reason"])

        with self.assertRaises(UserError):
            self.Sale.cc_textile_tablet_create_portal_user(second.id)
        self.assertFalse(second._cc_textile_portal_users())

    def test_login_can_be_disabled_and_enabled(self):
        partner = self._partner()
        self.Sale.cc_textile_tablet_create_portal_user(partner.id)

        payload = self.Sale.cc_textile_tablet_set_portal_user_active(partner.id, False)
        self.assertTrue(payload["login"]["exists"])
        self.assertFalse(payload["login"]["active"])

        payload = self.Sale.cc_textile_tablet_set_portal_user_active(partner.id, True)
        self.assertTrue(payload["login"]["active"])

    def test_only_staff_may_manage_access(self):
        partner = self._partner()
        portal_user = new_test_user(
            self.env, login="cc_textile_tablet_access_portal", groups="base.group_portal"
        )

        with self.assertRaises(AccessError):
            self.Sale.with_user(portal_user).cc_textile_tablet_customer_access(partner.id)

    # ── trial access ─────────────────────────────────────────────────────────

    def test_grant_trial_creates_the_login_and_opens_the_shop(self):
        partner = self._partner()

        payload = self.Sale.cc_textile_tablet_grant_trial(
            partner.id, customer_type_id=self.customer_type.id, minutes=60, notify=False
        )

        self.assertTrue(payload["trial"]["active"])
        self.assertTrue(payload["trial"]["browse_only"])
        self.assertGreater(payload["trial"]["seconds_left"], 0)
        self.assertEqual(payload["trial"]["customer_type"]["id"], self.customer_type.id)
        # A preview with no way in is worthless, so the login comes with it.
        self.assertTrue(payload["login"]["exists"])
        self.assertTrue(partner.cc_textile_is_approved_for_shop())

    def test_grant_trial_without_creating_a_login(self):
        partner = self._partner()

        payload = self.Sale.cc_textile_tablet_grant_trial(
            partner.id,
            customer_type_id=self.customer_type.id,
            minutes=60,
            notify=False,
            create_user=False,
        )

        self.assertTrue(payload["trial"]["active"])
        self.assertFalse(payload["login"]["exists"])

    def test_second_trial_is_refused_and_leaves_the_first_alone(self):
        partner = self._partner()
        self.Sale.cc_textile_tablet_grant_trial(
            partner.id, customer_type_id=self.customer_type.id, minutes=60, notify=False
        )

        with self.assertRaises(UserError):
            self.Sale.cc_textile_tablet_grant_trial(
                partner.id, customer_type_id=self.customer_type.id, minutes=60, notify=False
            )

        payload = self.Sale.cc_textile_tablet_customer_access(partner.id)
        self.assertTrue(payload["trial"]["active"])
        self.assertFalse(payload["trial"]["can_grant"])
        self.assertTrue(payload["trial"]["blocking_reason"])

    def test_revoke_trial_closes_the_shop(self):
        partner = self._partner()
        self.Sale.cc_textile_tablet_grant_trial(
            partner.id, customer_type_id=self.customer_type.id, minutes=60, notify=False
        )

        payload = self.Sale.cc_textile_tablet_revoke_trial(partner.id, notify=False)

        self.assertFalse(payload["trial"]["active"])
        self.assertFalse(partner.cc_textile_is_approved_for_shop())
        # The customer goes back into the review queue, not out of the funnel.
        self.assertEqual(partner.cc_textile_approval_state, "pending")
        # The login it created stays -- revoking a preview is not closing the account.
        self.assertTrue(payload["login"]["exists"])

    def test_revoke_without_a_trial_is_refused(self):
        partner = self._partner()
        with self.assertRaises(UserError):
            self.Sale.cc_textile_tablet_revoke_trial(partner.id, notify=False)

    def test_trial_is_refused_for_an_approved_customer(self):
        partner = self._partner()
        partner.cc_textile_customer_type_id = self.customer_type
        partner.action_cc_textile_approve()

        payload = self.Sale.cc_textile_tablet_customer_access(partner.id)
        self.assertFalse(payload["trial"]["can_grant"])
        self.assertTrue(payload["fully_approved"])

        with self.assertRaises(UserError):
            self.Sale.cc_textile_tablet_grant_trial(
                partner.id, customer_type_id=self.customer_type.id, minutes=60, notify=False
            )

    # ── payloads ─────────────────────────────────────────────────────────────

    def test_customer_detail_carries_the_access_block(self):
        partner = self._partner()
        partner.cc_textile_customer_type_id = self.customer_type

        detail = self.Sale.cc_textile_tablet_customer_detail(partner.id)

        self.assertIn("access", detail)
        self.assertEqual(detail["access"]["partner_id"], partner.id)
        config = detail["access"]["config"]
        # The configured duration is always offered as a one-tap option, whatever
        # it is set to.
        self.assertIn(
            config["duration_minutes"],
            [duration["minutes"] for duration in config["durations"]],
        )
        # The grant sheet opens on the type the customer already sits on, so a
        # trial never renders an empty shop by default.
        self.assertEqual(config["suggested_customer_type_id"], self.customer_type.id)

    def test_customer_rows_badge_login_and_trial(self):
        partner = self._partner("Badged Shop")
        self.Sale.cc_textile_tablet_grant_trial(
            partner.id, customer_type_id=self.customer_type.id, minutes=60, notify=False
        )

        rows = self.Sale.cc_textile_tablet_search_customers("Badged Shop")

        self.assertTrue(rows)
        row = next(r for r in rows if r["id"] == partner.id)
        self.assertTrue(row["trial_active"])
        self.assertTrue(row["has_login"])
