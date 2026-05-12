from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError


class CcTextileSetMediaWizard(models.TransientModel):
    _name = 'cc.textile.set.media.wizard'
    _description = 'Add Media to Textile Set Options'

    set_id = fields.Many2one(
        'cc.textile.set',
        string='Textile Set',
        required=True,
        readonly=True,
    )
    option_ids = fields.Many2many(
        'cc.textile.set.option',
        string='Set Options',
        required=True,
        domain="[('set_id', '=', set_id), ('product_tmpl_id', '!=', False)]",
    )
    replace_existing = fields.Boolean(
        string='Replace Existing Extra Media',
        help='Remove existing extra eCommerce media from the selected option products before adding these images.',
    )
    line_ids = fields.One2many(
        'cc.textile.set.media.wizard.line',
        'wizard_id',
        string='Images',
    )

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        set_id = values.get('set_id') or self.env.context.get('default_set_id')
        if set_id and 'option_ids' in fields_list and not values.get('option_ids'):
            default_option_ids = self.env.context.get('default_option_ids')
            if default_option_ids:
                options = self.env['cc.textile.set.option'].browse(default_option_ids).filtered(
                    lambda option: option.set_id.id == set_id and option.product_tmpl_id
                )
            else:
                options = self.env['cc.textile.set'].browse(set_id).option_ids.filtered('product_tmpl_id')
            values['option_ids'] = [Command.set(options.ids)]
        return values

    def action_apply(self):
        self.ensure_one()
        options = self.option_ids.filtered('product_tmpl_id')
        lines = self.line_ids.filtered(lambda line: line.image_1920 or line.video_url).sorted('sequence')
        if not options:
            raise UserError(_('Select at least one set option with a kit product.'))
        if not lines:
            raise UserError(_('Upload at least one media item.'))

        templates = options.mapped('product_tmpl_id')
        if self.replace_existing:
            templates.product_template_image_ids.unlink()

        first_image_line = lines.filtered('image_1920')[:1]
        image_values = []
        for template in templates:
            main_image_line = self.env['cc.textile.set.media.wizard.line']
            if first_image_line and (self.replace_existing or not template.image_1920):
                template.image_1920 = first_image_line.image_1920
                main_image_line = first_image_line
            image_values.extend(
                {
                    'name': line.name or template.display_name,
                    'sequence': line.sequence,
                    'image_1920': line.image_1920,
                    'video_url': line.video_url,
                    'product_tmpl_id': template.id,
                }
                for line in lines - main_image_line
            )
        if image_values:
            self.env['product.image'].create(image_values)
        return {'type': 'ir.actions.act_window_close'}


class CcTextileSetMediaWizardLine(models.TransientModel):
    _name = 'cc.textile.set.media.wizard.line'
    _description = 'Textile Set Media Upload Line'
    _order = 'sequence, id'

    wizard_id = fields.Many2one(
        'cc.textile.set.media.wizard',
        required=True,
        ondelete='cascade',
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(required=True, default=lambda self: _('Image'))
    image_1920 = fields.Image(string='Image')
    video_url = fields.Char(string='Video URL')
