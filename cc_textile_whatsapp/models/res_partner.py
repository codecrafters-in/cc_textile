from odoo import _, api, models
from odoo.exceptions import ValidationError


class ResPartner(models.Model):
    _inherit = "res.partner"

    # No "mobile" trigger: Odoo 19 removed res.partner.mobile (merged into
    # phone); phone_sanitized — what the check actually keys on — is derived
    # from phone + country.
    @api.constrains("phone", "country_id")
    def _check_unique_whatsapp_number(self):
        """Two customers must not share a WhatsApp number, or login is ambiguous.

        Keyed on ``phone_sanitized`` (the value the WhatsApp login resolves on)
        and limited to top-level partners — child/delivery contacts may legitimately
        reuse a company's number. Only fires on create/write, so existing duplicates
        do not block an upgrade.
        """
        for partner in self:
            if partner.parent_id:
                continue
            number = partner.phone_sanitized
            if not number:
                continue
            clash = self.sudo().search(
                [
                    ("id", "!=", partner.id),
                    ("parent_id", "=", False),
                    ("phone_sanitized", "=", number),
                ],
                limit=1,
            )
            if clash:
                raise ValidationError(
                    _(
                        "WhatsApp number %(number)s is already used by %(name)s. "
                        "Each customer must have a unique WhatsApp number.",
                        number=number,
                        name=clash.display_name,
                    )
                )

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
        # A number saved without its country code ("8460300889", or "918460300889"
        # with the code but no "+") is read against the partner's country.
        country = self.country_id or self.env.company.country_id
        return self.env["cc.wp.reports"]._to_e164(
            number,
            dial_code=str(country.phone_code) if country.phone_code else False,
            region=country.code or False,
        )
