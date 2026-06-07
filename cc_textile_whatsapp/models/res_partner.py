from odoo import models


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _whatsapp_phone(self):
        """Return the partner's WhatsApp number in E.164, or False.

        Prefers ``phone`` then ``mobile`` (when present), per the requirement
        that the user's phone/mobile is the WhatsApp number. Uses the
        ``phone_validation`` formatter when available and falls back to a
        digit-based reconstruction so it still yields clean E.164 even when the
        optional ``phonenumbers`` library is not installed.
        """
        if not self:
            return False
        partner = self[:1]
        for fname in ("phone", "mobile"):
            if fname in partner._fields and partner[fname]:
                formatted = partner._phone_format(fname=fname, force_format="E164")
                return partner._cc_wp_to_e164(formatted or partner[fname])
        if partner.phone_sanitized:
            return partner._cc_wp_to_e164(partner.phone_sanitized)
        return False

    def _cc_wp_to_e164(self, number):
        self.ensure_one()
        number = (number or "").strip()
        if not number:
            return False
        # Already clean E.164.
        if number.startswith("+") and number[1:].isdigit():
            return number
        digits = "".join(ch for ch in number if ch.isdigit())
        if not digits:
            return False
        if number.startswith("+"):
            return "+" + digits
        country = self.country_id or self.env.company.country_id
        code = country.phone_code or 91
        return "+%s%s" % (code, digits.lstrip("0"))
