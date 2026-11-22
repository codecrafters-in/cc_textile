import json

from odoo import _, fields, models
from odoo.exceptions import UserError

CAROUSEL_MIN_CARDS = 2
CAROUSEL_MAX_CARDS = 10


class CcWpReports(models.Model):
    _inherit = "cc.wp.reports"

    carousel_cards = fields.Integer(
        string="Carousel Cards",
        default=0,
        help="0 for a normal template. For a WhatsApp carousel template, the exact "
        "number of cards it was approved with (2-10): Meta only accepts sends with "
        "that many cards. On a carousel template the Body variables fill EACH "
        "card's text; the message text above the cards has no variables.",
    )

    def _build_payload(self, number, var_values, attachment=None):
        result = super()._build_payload(number, var_values, attachment=attachment)
        # ``fileName`` only belongs to document headers; an image header
        # carries just the public URL.
        if self.header_type == "image" and attachment is not None:
            template = result["payload"].get("template")
            if template:
                template.pop("fileName", None)
        return result

    # ------------------------------------------------------------------
    # Carousel
    # ------------------------------------------------------------------
    def _carousel_card_payload(self, attachment, card_values):
        """One Interakt carousel card: image header + card body values.

        Interakt does not publish its carousel keys; this mirrors its normal
        template keys (``headerValues``/``bodyValues``) per card. If a test
        send shows other key names, this is the only place to change.
        """
        return {
            "headerValues": [self._attachment_public_url(attachment)],
            "bodyValues": card_values,
        }

    def _build_carousel_payload(self, number, cards, partner=None):
        """``cards``: list of ``{"attachment": ir.attachment, "values": dict}``."""
        self.ensure_one()
        country_code, phone_number = self._split_number(number)
        rendered_cards = []
        preview_cards = []
        for card in cards:
            values = self.variable_ids._get_values(
                partner or self.env["res.partner"], dict(card["values"])
            )
            rendered_cards.append(self._carousel_card_payload(
                card["attachment"], self._ordered_values("body", values),
            ))
            preview_cards.append(self._render_body(self.body, values))
        payload = {
            "countryCode": country_code,
            "phoneNumber": phone_number,
            "type": "Template",
            "template": {
                "name": self.interakt_template_name,
                "languageCode": self.lang_code or "en",
                "carouselCards": rendered_cards,
            },
        }
        preview = _("Carousel of %s designs:", len(cards)) + "\n\n" + "\n\n".join(preview_cards)
        return {"number": number, "payload": payload, "body": preview}

    def send_carousel(self, partner, cards, category=False, account=None):
        """Send one carousel message to ``partner``. Returns the cc.wp.message."""
        self.ensure_one()
        if len(cards) != self.carousel_cards:
            raise UserError(_(
                "Template %(name)s needs exactly %(need)s designs, got %(got)s.",
                name=self.name, need=self.carousel_cards, got=len(cards),
            ))
        account = account or self.env["cc.wp.account"]._get_default_account()
        if not account:
            raise UserError(_("Configure a WhatsApp (Interakt) account first."))
        Message = self.env["cc.wp.message"]
        common = {
            "report_id": self.id,
            "account_id": account.id,
            "model": partner._name,
            "res_id": partner.id,
            "category": category or self.category,
            "attachment_id": cards[0]["attachment"].id,
        }
        number = self._resolve_number(partner)
        if not number:
            return Message.create({
                **common,
                "body": _("Carousel of %s designs", len(cards)),
                "state": "error",
                "failure_type": "phone_invalid",
                "failure_reason": _("No valid WhatsApp number found for this record."),
            })
        rendered = self._build_carousel_payload(number, cards, partner=partner)
        message = Message.create({
            **common,
            "body": rendered["body"],
            "mobile_number": rendered["number"],
            "payload_json": json.dumps(rendered["payload"]),
            "payload_type": "Template",
        })
        message._send()
        return message
