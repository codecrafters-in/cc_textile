import json

from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from odoo.addons.website_sale.tests.common import MockRequest, WebsiteSaleCommon
from odoo.addons.cc_textile_customer_approval.controllers.main import (
    CCTextileCustomerPortal,
)


@tagged("post_install", "-at_install", "cc_textile_customer_approval")
class TestPortalApprovalSecurity(WebsiteSaleCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.portal_user = new_test_user(
            cls.env,
            login="cc_textile_approval_portal",
            groups="base.group_portal",
            password="password",
        )
        cls.portal_partner = cls.portal_user.partner_id
        cls.country = cls.env.ref("base.us")
        cls.state = cls.env.ref("base.state_us_39")
        cls.customer_type = cls.env.ref("cc_textile_customer_approval.customer_type_retailer")
        cls.customer_type_wholesaler = cls.env.ref(
            "cc_textile_customer_approval.customer_type_wholesaler"
        )

    def _approval_form_values(self, **extra):
        values = {
            "name": "Portal Buyer",
            "email": "portal-buyer@example.com",
            "phone": "+1 555 123 4567",
            "company_name": "Portal Buyer LLC",
            "vat": "GST12345",
            "street": "215 Vine St",
            "street2": "",
            "city": "Scranton",
            "state_id": str(self.state.id),
            "country_id": str(self.country.id),
            "zip": "18503",
            "cc_textile_business_type": "wholesaler",
            "cc_textile_gst_available": "yes",
            "cc_textile_interested_product": "kurti",
            "cc_textile_approval_submit": "1",
            "callback": "/my/account",
        }
        values.update(extra)
        return values

    def test_approval_fields_are_not_frontend_writable(self):
        writable_fields = self.env["res.partner"]._get_frontend_writable_fields()

        self.assertIn("state_id", writable_fields, "Portal may edit the standard address state.")
        self.assertNotIn("cc_textile_approval_state", writable_fields)
        self.assertNotIn("cc_textile_details_submitted", writable_fields)
        self.assertNotIn("cc_textile_customer_type_id", writable_fields)

    def test_customer_approval_search_view_has_report_filters(self):
        search_view = self.env.ref(
            "cc_textile_customer_approval.res_partner_view_search_customer_approval"
        )

        self.assertIn('name="cc_textile_b2b_customer"', search_view.arch_db)
        self.assertIn("cc_textile_details_submitted','=',True", search_view.arch_db)
        self.assertIn('name="cc_textile_rejected"', search_view.arch_db)
        self.assertIn("cc_textile_approval_state','=','rejected", search_view.arch_db)
        self.assertIn("'group_by': 'state_id'", search_view.arch_db)
        self.assertIn("'group_by': 'cc_textile_customer_type_id'", search_view.arch_db)

    def test_contacts_action_defaults_to_b2b_customer_filter(self):
        action = self.env.ref("contacts.action_contacts")

        self.assertTrue(safe_eval(action.context).get("search_default_cc_textile_b2b_customer"))

    def test_malicious_portal_submit_cannot_approve_or_assign_customer_type(self):
        controller = CCTextileCustomerPortal()
        self.portal_partner.write({
            "cc_textile_approval_state": "rejected",
            "cc_textile_details_submitted": False,
            "cc_textile_customer_type_id": False,
        })

        with MockRequest(
            self.env(user=self.portal_user),
            website=self.website,
        ) as request:
            request.session.uid = self.portal_user.id
            response = CCTextileCustomerPortal.portal_address_submit.__wrapped__(
                controller,
                partner_id=self.portal_partner.id,
                # Declares "wholesaler" but tries to force a VIP customer type and an
                # approved state directly.
                **self._approval_form_values(
                    cc_textile_business_type="wholesaler",
                    cc_textile_approval_state="approved",
                    cc_textile_details_submitted="1",
                    cc_textile_customer_type_id=str(
                        self.env.ref("cc_textile_customer_approval.customer_type_vip").id
                    ),
                )
            )

        self.assertEqual(json.loads(response), {"redirectUrl": "/my"})
        self.portal_partner.invalidate_recordset()
        self.assertEqual(self.portal_partner.cc_textile_approval_state, "pending")
        self.assertTrue(self.portal_partner.cc_textile_details_submitted)
        # The directly-posted VIP type is ignored; the customer type is server-derived
        # from the declared business type (wholesaler).
        self.assertEqual(
            self.portal_partner.cc_textile_customer_type_id,
            self.customer_type_wholesaler,
        )

    def test_approval_requires_business_type_and_interested_product(self):
        controller = CCTextileCustomerPortal()
        self.portal_partner.write({
            "cc_textile_details_submitted": False,
            "cc_textile_customer_type_id": False,
        })

        with MockRequest(
            self.env(user=self.portal_user),
            website=self.website,
        ) as request:
            request.session.uid = self.portal_user.id
            response = CCTextileCustomerPortal.portal_address_submit.__wrapped__(
                controller,
                partner_id=self.portal_partner.id,
                **self._approval_form_values(
                    cc_textile_business_type="",
                    cc_textile_interested_product="",
                )
            )

        payload = json.loads(response)
        self.assertIn("cc_textile_business_type", payload["invalid_fields"])
        self.assertIn("cc_textile_interested_product", payload["invalid_fields"])
        self.portal_partner.invalidate_recordset()
        self.assertFalse(self.portal_partner.cc_textile_details_submitted)

    def test_pending_customer_cannot_update_details(self):
        controller = CCTextileCustomerPortal()
        # A submitted record awaiting review is locked.
        self.portal_partner.write({
            "cc_textile_details_submitted": True,
            "cc_textile_approval_state": "pending",
        })
        partner_as_user = self.portal_partner.with_user(self.portal_user)
        self.assertTrue(self.portal_partner.cc_textile_is_locked_for_edit())
        self.assertFalse(partner_as_user._can_be_edited_by_current_customer())

        with MockRequest(
            self.env(user=self.portal_user),
            website=self.website,
        ) as request:
            request.session.uid = self.portal_user.id
            response = CCTextileCustomerPortal.portal_address_submit.__wrapped__(
                controller,
                partner_id=self.portal_partner.id,
                **self._approval_form_values(company_name="Changed Name"),
            )

        payload = json.loads(response)
        self.assertNotIn("redirectUrl", payload)
        self.assertTrue(payload["messages"])
        self.portal_partner.invalidate_recordset()
        # Nothing was changed while under review.
        self.assertEqual(self.portal_partner.cc_textile_approval_state, "pending")

    def test_approved_and_rejected_customers_can_update_details(self):
        # Approved customers may edit (which sends them back to review), and
        # rejected customers may fix and resubmit -- neither is locked.
        partner_as_user = self.portal_partner.with_user(self.portal_user)
        self.portal_partner.write({
            "cc_textile_details_submitted": True,
            "cc_textile_approval_state": "approved",
        })
        self.assertFalse(self.portal_partner.cc_textile_is_locked_for_edit())
        self.assertTrue(partner_as_user._can_be_edited_by_current_customer())

        self.portal_partner.cc_textile_approval_state = "rejected"
        self.assertFalse(self.portal_partner.cc_textile_is_locked_for_edit())
        self.assertTrue(partner_as_user._can_be_edited_by_current_customer())

    def test_gst_number_required_only_when_available(self):
        controller = CCTextileCustomerPortal()

        with MockRequest(
            self.env(user=self.portal_user),
            website=self.website,
        ) as request:
            request.session.uid = self.portal_user.id
            response = CCTextileCustomerPortal.portal_address_submit.__wrapped__(
                controller,
                partner_id=self.portal_partner.id,
                **self._approval_form_values(
                    cc_textile_gst_available="yes",
                    vat="",
                )
            )

        self.assertIn("vat", json.loads(response)["invalid_fields"])
