from odoo import _, fields, models
from odoo.exceptions import UserError


def _apply_media_to_product_template(template, lines, replace_existing, first_image_required_message):
    lines = lines.filtered(lambda line: line.image_1920 or line.video_url).sorted('sequence')
    first_image_line = lines.filtered('image_1920')[:1]
    if not first_image_line:
        raise UserError(first_image_required_message)

    if replace_existing:
        template.product_template_image_ids.unlink()

    template.image_1920 = first_image_line.image_1920
    image_values = [
        {
            'name': line.name or template.display_name,
            'sequence': line.sequence,
            'image_1920': line.image_1920,
            'video_url': line.video_url,
            'product_tmpl_id': template.id,
        }
        for line in lines
        if line.id != first_image_line.id
    ]
    if image_values:
        template.env['product.image'].create(image_values)


class CcTextileSetProductMediaWizard(models.TransientModel):
    _name = 'cc.textile.set.product.media.wizard'
    _description = 'Add Media to Textile Set Product'

    set_id = fields.Many2one(
        'cc.textile.set',
        string='Textile Set',
        required=True,
        readonly=True,
    )
    replace_existing = fields.Boolean(
        string='Replace Existing Extra Media',
        help='Remove existing extra eCommerce media from the combo product before adding these images.',
    )
    line_ids = fields.One2many(
        'cc.textile.set.product.media.wizard.line',
        'wizard_id',
        string='Images',
    )

    def action_apply(self):
        self.ensure_one()
        template = self.set_id.product_tmpl_id
        if not template:
            raise UserError(_('Create the combo product before adding set images.'))
        _apply_media_to_product_template(
            template,
            self.line_ids,
            self.replace_existing,
            _('Upload at least one image. The first image is used as the main set product image.'),
        )
        return {'type': 'ir.actions.act_window_close'}


class CcTextileSetProductMediaWizardLine(models.TransientModel):
    _name = 'cc.textile.set.product.media.wizard.line'
    _description = 'Textile Set Product Media Upload Line'
    _order = 'sequence, id'

    wizard_id = fields.Many2one(
        'cc.textile.set.product.media.wizard',
        required=True,
        ondelete='cascade',
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True, default=lambda self: _('Image'))
    image_1920 = fields.Image(string='Image')
    video_url = fields.Char(string='Video URL')


class CcTextileBundleProductMediaWizard(models.TransientModel):
    _name = 'cc.textile.bundle.product.media.wizard'
    _description = 'Add Media to Textile Bundle Product'

    bundle_id = fields.Many2one(
        'cc.textile.bundle',
        string='Textile Bundle',
        required=True,
        readonly=True,
    )
    replace_existing = fields.Boolean(
        string='Replace Existing Extra Media',
        help='Remove existing extra eCommerce media from the bundle product before adding these images.',
    )
    line_ids = fields.One2many(
        'cc.textile.bundle.product.media.wizard.line',
        'wizard_id',
        string='Images',
    )

    def action_apply(self):
        self.ensure_one()
        template = self.bundle_id.product_tmpl_id
        if not template:
            raise UserError(_('Create the bundle product before adding bundle images.'))
        _apply_media_to_product_template(
            template,
            self.line_ids,
            self.replace_existing,
            _('Upload at least one image. The first image is used as the main bundle product image.'),
        )
        return {'type': 'ir.actions.act_window_close'}


class CcTextileBundleProductMediaWizardLine(models.TransientModel):
    _name = 'cc.textile.bundle.product.media.wizard.line'
    _description = 'Textile Bundle Product Media Upload Line'
    _order = 'sequence, id'

    wizard_id = fields.Many2one(
        'cc.textile.bundle.product.media.wizard',
        required=True,
        ondelete='cascade',
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True, default=lambda self: _('Image'))
    image_1920 = fields.Image(string='Image')
    video_url = fields.Char(string='Video URL')
