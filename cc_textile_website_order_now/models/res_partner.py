import re

from odoo import _, fields, models
from odoo.exceptions import ValidationError

PAN_NUMBER_RE = re.compile(r'^[A-Z]{5}[0-9]{4}[A-Z]$')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    cc_textile_pan_image = fields.Image(
        string='PAN Card Photo',
        max_width=1920,
        max_height=1920,
        help='Photo of the PAN card collected during website checkout.',
    )

    def _cc_textile_get_tax_identity(self):
        """Return the GST or PAN identity used to gate website order confirmation.

        GST and PAN are company-level identifiers, so they are read from the
        commercial partner. Returns an empty dict when neither is set.
        """
        self.ensure_one()
        partner = self.commercial_partner_id
        if partner.vat:
            return {'type': 'gst', 'value': partner.vat}
        if partner.l10n_in_pan_entity_id:
            return {
                'type': 'pan',
                'value': partner.l10n_in_pan_entity_id.name,
                'has_image': bool(partner.cc_textile_pan_image),
            }
        return {}

    def _cc_textile_set_pan(self, pan_number, pan_image_b64):
        self.ensure_one()
        pan_number = (pan_number or '').strip().upper()
        if not PAN_NUMBER_RE.match(pan_number):
            raise ValidationError(_(
                'PAN number "%s" is not valid. It must be 10 characters, e.g. AAAPA1234A.',
                pan_number,
            ))
        if not pan_image_b64:
            raise ValidationError(_('Please upload a photo of your PAN card.'))

        pan_entity = self.env['l10n_in.pan.entity'].sudo()
        entity = pan_entity.search([('name', '=', pan_number)], limit=1)
        if not entity:
            entity = pan_entity.create({'name': pan_number})
        self.commercial_partner_id.sudo().write({
            'l10n_in_pan_entity_id': entity.id,
            'cc_textile_pan_image': pan_image_b64,
        })
