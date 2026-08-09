import base64
import binascii
import re

from odoo import api, models

_DATA_URI = re.compile(r'^data:image/[a-zA-Z0-9.+-]+;base64,', re.IGNORECASE)


class CcTextileBundleComposerImages(models.TransientModel):
    """Product photos for the composer chain.

    The mobile wizard collects photos per level and ships them inside the same
    ``composer_create`` / ``composer_update`` payload as everything else, as
    already-downscaled ``data:`` URIs. Each level's FIRST image becomes that
    product's ``image_1920`` cover and the rest become ``product.image`` gallery
    rows -- the same shape ``cc_textile_set_product_media_wizard`` writes, so a
    bundle built on the phone is indistinguishable from one built in the backend.

    Levels are independent: an empty list leaves that product's existing media
    untouched, which is what makes a no-op edit safe.
    """

    _inherit = 'cc.textile.bundle.composer'

    # ------------------------------------------------------------------
    # Decoding
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_composer_decode_image(self, value):
        """A base64 payload Odoo can store, or None when it is not usable."""
        if not value or not isinstance(value, str):
            return None
        raw = _DATA_URI.sub('', value.strip())
        if not raw:
            return None
        try:
            # Validate rather than trust the client: a truncated upload would
            # otherwise raise deep inside the image column's own processing.
            base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            return None
        return raw.encode('ascii')

    @api.model
    def _cc_textile_composer_decode_images(self, values):
        if not values:
            return []
        decoded = []
        for value in values:
            image = self._cc_textile_composer_decode_image(value)
            if image:
                decoded.append(image)
        return decoded

    # ------------------------------------------------------------------
    # Writing
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_composer_replace_images(self, product):
        """Drop the gallery rows this writer owns before rewriting them."""
        if not product:
            return
        if product._name == 'product.product':
            product.product_variant_image_ids.unlink()
        else:
            product.product_template_image_ids.unlink()

    @api.model
    def _cc_textile_composer_write_images(self, product, images):
        """Cover + gallery for one template or variant.

        ``product`` may be a ``product.template`` or a ``product.product``;
        extra images hang off the variant when given one, so two colourways of
        the same garment keep their own galleries.
        """
        if not product or not images:
            return
        product.image_1920 = images[0]
        extra = images[1:]
        if not extra:
            return
        if product._name == 'product.product':
            model, link = 'product.image', {'product_variant_id': product.id}
        else:
            model, link = 'product.image', {'product_tmpl_id': product.id}
        self.env[model].create([
            dict(
                link,
                name='%s %s' % (product.display_name, index + 2),
                sequence=(index + 2) * 10,
                image_1920=image,
            )
            for index, image in enumerate(extra)
        ])

    @api.model
    def _cc_textile_composer_apply_images(self, build_result, payload, replace=False):
        """Write the payload's photos across the created/edited chain.

        ``replace`` is set on an edit, where a level is only rewritten when the
        client flagged it as touched -- otherwise reopening a bundle and saving
        it would append the gallery it just read back onto itself.
        """
        payload = payload or {}

        def wanted(images, touched):
            if replace and not touched:
                return None
            return self._cc_textile_composer_decode_images(images)

        bundle = build_result.get('bundle')
        if bundle and bundle.product_tmpl_id:
            images = wanted(payload.get('bundle_images'), payload.get('bundle_images_touched'))
            if images is not None:
                if replace:
                    self._cc_textile_composer_replace_images(bundle.product_tmpl_id)
                self._cc_textile_composer_write_images(bundle.product_tmpl_id, images)

        for set_result in build_result.get('sets', []):
            set_payload = set_result.get('payload') or {}
            # Sets added by reference keep whatever media they already have.
            if (set_payload.get('mode') or 'new') == 'existing':
                continue

            set_bundle = set_result.get('set_bundle')
            if set_bundle and set_bundle.product_tmpl_id:
                images = wanted(
                    set_payload.get('set_images'), set_payload.get('set_images_touched')
                )
                if images is not None:
                    if replace:
                        self._cc_textile_composer_replace_images(set_bundle.product_tmpl_id)
                    self._cc_textile_composer_write_images(set_bundle.product_tmpl_id, images)

            for component_result in set_result.get('components', []):
                variant = component_result.get('variant')
                component = component_result.get('payload') or {}
                images = wanted(component.get('images'), component.get('images_touched'))
                if images is None:
                    continue
                if replace:
                    self._cc_textile_composer_replace_images(variant)
                self._cc_textile_composer_write_images(variant, images)

    # ------------------------------------------------------------------
    # Reading (edit mode)
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_composer_product_images(self, product):
        """This product's photos as data URIs, cover first.

        Read at the 1024 size rather than 1920: the wizard only ever renders
        thumbnails, and the full-size originals would bloat the edit payload.
        """
        if not product:
            return []
        uris = []
        if product.image_1024:
            uris.append('data:image/jpeg;base64,%s' % product.image_1024.decode())
        if product._name == 'product.product':
            extra = product.product_variant_image_ids
        else:
            extra = product.product_template_image_ids
        for image in extra.sorted(lambda record: (record.sequence, record.id)):
            if image.image_1024:
                uris.append('data:image/jpeg;base64,%s' % image.image_1024.decode())
        return uris

    # ------------------------------------------------------------------
    # Hooks
    # ------------------------------------------------------------------
    @api.model
    def _cc_textile_composer_after_create(self, build_result, payload):
        super()._cc_textile_composer_after_create(build_result, payload)
        self._cc_textile_composer_apply_images(build_result, payload)

    @api.model
    def _cc_textile_composer_after_update(self, update_result, payload):
        super()._cc_textile_composer_after_update(update_result, payload)
        self._cc_textile_composer_apply_images(update_result, payload, replace=True)
