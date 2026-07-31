from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged, TransactionCase


@tagged("post_install", "-at_install", "cc_textile_trial_access")
class TestTextileTrialAccess(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pricelist = cls.env["product.pricelist"].create({"name": "Trial Test Pricelist"})
        cls.customer_type = cls.env["cc.textile.customer.type"].create({
            "name": "Trial Test Retailer",
            "code": "trial_test_retailer",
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
        # Grant/revoke notify over WhatsApp; keep the tests off the network.
        whatsapp = patch.object(
            type(cls.env["res.partner"]),
            "_cc_textile_send_whatsapp",
            lambda self, code, values=None: None,
        )
        whatsapp.start()
        cls.addClassCleanup(whatsapp.stop)
        cls.phone_seq = iter(range(1, 999))

    def _partner(self, name="Trial Customer"):
        # Unique number per contact: the WhatsApp login module enforces it.
        return self.env["res.partner"].create({
            "name": name,
            "phone": "+9190000%05d" % next(self.phone_seq),
        })

    def _grant(self, partner, minutes=120):
        return partner.cc_textile_grant_trial(
            customer_type=self.customer_type, minutes=minutes, notify=False
        )

    def test_trial_opens_the_shop_and_expiry_closes_it(self):
        partner = self._partner()
        self.assertFalse(partner.cc_textile_is_approved_for_shop())

        self._grant(partner)
        self.assertTrue(partner.cc_textile_trial_active)
        self.assertTrue(partner.cc_textile_is_approved_for_shop())
        # The trial supplies the customer type, so the shop has something to show.
        self.assertEqual(partner.cc_textile_customer_type_id, self.customer_type)

        # The window is checked against "now" on every read, so simply moving the
        # expiry into the past closes access -- no cron run required.
        partner.cc_textile_trial_expires_at = fields.Datetime.now() - timedelta(seconds=1)
        self.assertFalse(partner.cc_textile_trial_active)
        self.assertFalse(partner.cc_textile_is_approved_for_shop())

    def test_trial_customer_is_browse_only(self):
        partner = self._partner()
        self._grant(partner)
        self.assertTrue(partner.cc_textile_trial_is_browse_only())

    def test_approved_customer_is_never_browse_only(self):
        """A stale trial stamp must not restrict a genuinely approved customer."""
        partner = self._partner()
        self._grant(partner)
        partner.write({
            "cc_textile_details_submitted": True,
            "cc_textile_approval_state": "approved",
        })
        self.assertTrue(partner.cc_textile_trial_active)
        self.assertFalse(partner.cc_textile_trial_is_browse_only())

    def test_cron_resets_state_and_clears_trial_customer_type(self):
        partner = self._partner()
        self._grant(partner)
        partner.cc_textile_trial_expires_at = fields.Datetime.now() - timedelta(minutes=1)

        self.env["res.partner"]._cc_textile_cron_expire_trials()

        self.assertFalse(partner.cc_textile_trial_expires_at)
        self.assertFalse(partner.cc_textile_customer_type_id)
        self.assertFalse(partner.cc_textile_trial_customer_type_id)
        self.assertEqual(partner.cc_textile_approval_state, "pending")
        self.assertTrue(partner.cc_textile_trial_ended_at)

    def test_expiry_never_demotes_a_customer_approved_meanwhile(self):
        """Approving during the preview must survive the trial ending."""
        partner = self._partner()
        self._grant(partner)
        partner.write({
            "cc_textile_details_submitted": True,
            "cc_textile_approval_state": "approved",
        })
        partner.cc_textile_trial_expires_at = fields.Datetime.now() - timedelta(minutes=1)

        self.env["res.partner"]._cc_textile_cron_expire_trials()

        self.assertEqual(partner.cc_textile_approval_state, "approved")
        self.assertTrue(partner.cc_textile_is_approved_for_shop())
        # They were approved on the trial's customer type, so it has to stay.
        self.assertEqual(partner.cc_textile_customer_type_id, self.customer_type)

    def test_cron_leaves_a_running_trial_alone(self):
        partner = self._partner()
        self._grant(partner)
        expires_at = partner.cc_textile_trial_expires_at

        self.env["res.partner"]._cc_textile_cron_expire_trials()

        self.assertEqual(partner.cc_textile_trial_expires_at, expires_at)
        self.assertEqual(partner.cc_textile_customer_type_id, self.customer_type)

    def test_expiry_keeps_a_customer_type_the_reviewer_chose(self):
        """Only the type the trial introduced is cleared again."""
        partner = self._partner()
        partner.cc_textile_customer_type_id = self.customer_type
        self._grant(partner)
        self.assertFalse(partner.cc_textile_trial_customer_type_id)

        partner.cc_textile_trial_expires_at = fields.Datetime.now() - timedelta(minutes=1)
        self.env["res.partner"]._cc_textile_cron_expire_trials()

        self.assertEqual(partner.cc_textile_customer_type_id, self.customer_type)

    def test_second_trial_is_refused_by_the_limit(self):
        partner = self._partner()
        self._grant(partner)
        partner.cc_textile_trial_expires_at = fields.Datetime.now() - timedelta(minutes=1)
        self.env["res.partner"]._cc_textile_cron_expire_trials()

        self.assertTrue(partner.cc_textile_trial_blocking_reason())
        with self.assertRaises(UserError):
            self._grant(partner)

    def test_cooldown_blocks_then_releases(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "cc_textile_trial_access.max_trials", "0"
        )
        self.env["ir.config_parameter"].sudo().set_param(
            "cc_textile_trial_access.cooldown_days", "3"
        )
        partner = self._partner()
        self._grant(partner)
        partner.cc_textile_trial_expires_at = fields.Datetime.now() - timedelta(minutes=1)
        self.env["res.partner"]._cc_textile_cron_expire_trials()

        with self.assertRaises(UserError):
            self._grant(partner)

        partner.cc_textile_trial_ended_at = fields.Datetime.now() - timedelta(days=4)
        self._grant(partner)
        self.assertTrue(partner.cc_textile_trial_active)

    def test_unconfigured_settings_fall_back_to_the_defaults(self):
        """A fresh install has no parameters saved yet.

        ``get_param`` answers False then, and ``int(False)`` is a silent 0 -- which
        would read as "unlimited trials" instead of the intended cap of one.
        """
        Partner = self.env["res.partner"]
        self.env["ir.config_parameter"].sudo().search([
            ("key", "like", "cc_textile_trial_access.%"),
        ]).unlink()

        self.assertEqual(Partner._cc_textile_trial_max_count(), 1)
        self.assertEqual(Partner._cc_textile_trial_duration_minutes(), 120)
        self.assertEqual(Partner._cc_textile_trial_cooldown_days(), 0)
        self.assertFalse(Partner._cc_textile_trial_default_customer_type())

        partner = self._partner()
        self._grant(partner)
        partner.cc_textile_trial_expires_at = fields.Datetime.now() - timedelta(minutes=1)
        Partner._cc_textile_cron_expire_trials()
        with self.assertRaises(UserError):
            self._grant(partner)

    def test_grant_without_customer_type_is_refused(self):
        """With no customer type the shop renders empty, so it cannot be skipped."""
        partner = self._partner()
        with patch.object(
            type(self.env["res.partner"]),
            "_cc_textile_trial_default_customer_type",
            lambda self: self.env["cc.textile.customer.type"],
        ):
            with self.assertRaises(UserError):
                partner.cc_textile_grant_trial(minutes=60, notify=False)

    def test_blocked_customer_cannot_get_a_trial(self):
        partner = self._partner()
        partner.cc_textile_approval_state = "blocked"
        with self.assertRaises(UserError):
            self._grant(partner)

    def test_trial_active_search_filter(self):
        live = self._partner("Trial Live")
        self._grant(live)
        stale = self._partner("Trial Stale")
        self._grant(stale)
        stale.cc_textile_trial_expires_at = fields.Datetime.now() - timedelta(minutes=1)

        active = self.env["res.partner"].search([("cc_textile_trial_active", "=", True)])
        self.assertIn(live, active)
        self.assertNotIn(stale, active)

        inactive = self.env["res.partner"].search([("cc_textile_trial_active", "=", False)])
        self.assertIn(stale, inactive)
        self.assertNotIn(live, inactive)

    def test_wizard_grants_with_its_own_duration(self):
        partner = self._partner()
        wizard = self.env["cc.textile.trial.grant.wizard"].with_context(
            active_model="res.partner", active_id=partner.id, active_ids=partner.ids
        ).create({
            "partner_id": partner.id,
            "customer_type_id": self.customer_type.id,
            "duration_minutes": 30,
            "notify_whatsapp": False,
        })
        self.assertTrue(wizard.expires_at)
        wizard.action_confirm()

        self.assertTrue(partner.cc_textile_trial_active)
        remaining = partner.cc_textile_trial_expires_at - fields.Datetime.now()
        self.assertLessEqual(remaining, timedelta(minutes=30))
        self.assertGreater(remaining, timedelta(minutes=25))

    def test_trial_on_company_covers_its_child_contact(self):
        company = self.env["res.partner"].create({"name": "Trial Co", "is_company": True})
        child = self.env["res.partner"].create({"name": "Trial Contact", "parent_id": company.id})
        child.cc_textile_grant_trial(
            customer_type=self.customer_type, minutes=60, notify=False
        )
        # Stored on the commercial partner, because visibility and pricing both
        # resolve through it -- but readable from the child the website gate uses.
        self.assertTrue(company.cc_textile_trial_expires_at)
        self.assertFalse(child.cc_textile_trial_expires_at)
        self.assertTrue(child.cc_textile_is_approved_for_shop())
