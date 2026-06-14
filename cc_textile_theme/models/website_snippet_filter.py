from odoo import models

# Product image resolutions the Design Grid may request. Anything else falls back
# to Medium so a tampered/legacy value can never point image_url at a junk field.
CC_VALID_IMAGE_SIZES = ("128", "256", "512", "1024")


class WebsiteSnippetFilter(models.Model):
    _inherit = "website.snippet.filter"

    def _render(self, template_key, limit, search_domain=None, with_sample=False,
                res_model=None, res_id=None, **custom_template_data):
        # The CC "Design Card" templates pick the product image resolution from the
        # ``image_size`` value chosen in the Design Grid snippet options. Default and
        # sanitise it here so the template always has a safe value -- even if one of
        # these card templates is used on a native Products snippet that does not
        # send the option.
        if "cc_card" in template_key:
            size = str(custom_template_data.get("image_size") or "512")
            custom_template_data["image_size"] = size if size in CC_VALID_IMAGE_SIZES else "512"
        return super()._render(
            template_key, limit, search_domain=search_domain, with_sample=with_sample,
            res_model=res_model, res_id=res_id, **custom_template_data,
        )
