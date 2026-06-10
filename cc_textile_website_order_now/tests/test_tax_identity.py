import base64

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged

VALID_PAN = 'AAAPA1234A'
PAN_IMAGE = base64.b64encode(
    base64.b64decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk'
        'YPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=='
    )
)


@tagged('post_install', '-at_install', 'cc_textile_website_order_now')
class TestTaxIdentity(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Tax Identity Customer'})

    def test_no_identity(self):
        self.assertEqual(self.partner._cc_textile_get_tax_identity(), {})

    def test_gst_identity(self):
        self.partner.vat = '24AAAPA1234A1ZZ'
        identity = self.partner._cc_textile_get_tax_identity()
        self.assertEqual(identity['type'], 'gst')
        self.assertEqual(identity['value'], '24AAAPA1234A1ZZ')

    def test_set_pan_creates_entity_and_saves_image(self):
        self.partner._cc_textile_set_pan(' aaapa1234a ', PAN_IMAGE)
        identity = self.partner._cc_textile_get_tax_identity()
        self.assertEqual(identity['type'], 'pan')
        self.assertEqual(identity['value'], VALID_PAN)
        self.assertTrue(identity['has_image'])
        self.assertEqual(self.partner.l10n_in_pan_entity_id.name, VALID_PAN)

    def test_set_pan_reuses_existing_entity(self):
        entity = self.env['l10n_in.pan.entity'].create({'name': VALID_PAN})
        self.partner._cc_textile_set_pan(VALID_PAN, PAN_IMAGE)
        self.assertEqual(self.partner.l10n_in_pan_entity_id, entity)

    def test_invalid_pan_rejected(self):
        with self.assertRaises(ValidationError):
            self.partner._cc_textile_set_pan('NOTAPAN123', PAN_IMAGE)

    def test_missing_image_rejected(self):
        with self.assertRaises(ValidationError):
            self.partner._cc_textile_set_pan(VALID_PAN, False)

    def test_gst_wins_over_pan(self):
        self.partner._cc_textile_set_pan(VALID_PAN, PAN_IMAGE)
        self.partner.vat = '24AAAPA1234A1ZZ'
        self.assertEqual(self.partner._cc_textile_get_tax_identity()['type'], 'gst')

    def test_identity_read_from_commercial_partner(self):
        company = self.env['res.partner'].create({
            'name': 'Tax Identity Company',
            'is_company': True,
            'vat': '24AAAPA1234A1ZZ',
        })
        contact = self.env['res.partner'].create({
            'name': 'Tax Identity Contact',
            'parent_id': company.id,
        })
        self.assertEqual(contact._cc_textile_get_tax_identity()['type'], 'gst')
