import json

from odoo import _, api, fields, models
from odoo.http import request
from odoo.tools import float_round


class CcTextileSet(models.Model):
    _name = 'cc.textile.set'
    _description = 'Textile Set'
    _order = 'id desc'

    name = fields.Char(required=True)
    code = fields.Char(required=True, copy=False, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Combo Product',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    is_published = fields.Boolean(
        string='Published on Website',
        related='product_tmpl_id.is_published',
        readonly=False,
    )
    website_published = fields.Boolean(
        string='Visible on Current Website',
        related='product_tmpl_id.website_published',
        readonly=False,
    )
    website_url = fields.Char(
        string='Website URL',
        related='product_tmpl_id.website_url',
        readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='product_tmpl_id.currency_id',
        readonly=True,
    )
    list_price = fields.Float(
        string='Sales Price',
        related='product_tmpl_id.list_price',
        readonly=False,
    )
    barcode = fields.Char(
        string='Set Barcode',
        related='product_tmpl_id.barcode',
        readonly=False,
    )
    image_1920 = fields.Image(
        string='Set Image',
        related='product_tmpl_id.image_1920',
        readonly=False,
    )
    product_media_count = fields.Integer(
        string='Set Media',
        compute='_compute_product_media_count',
    )
    categ_id = fields.Many2one(
        'product.category',
        string='Product Category',
        related='product_tmpl_id.categ_id',
        readonly=False,
    )
    public_categ_ids = fields.Many2many(
        'product.public.category',
        string='Website Categories',
        related='product_tmpl_id.public_categ_ids',
        readonly=False,
    )
    pricelist_rule_ids = fields.One2many(
        related='product_tmpl_id.pricelist_rule_ids',
        readonly=False,
    )
    product_variant_count = fields.Integer(
        related='product_tmpl_id.product_variant_count',
        readonly=True,
    )
    combo_id = fields.Many2one(
        'product.combo',
        string='Combo Choice',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    matching_attribute_ids = fields.Many2many(
        'product.attribute',
        string='Matching Attributes',
        readonly=True,
    )
    option_ids = fields.One2many('cc.textile.set.option', 'set_id', string='Options')
    option_count = fields.Integer(compute='_compute_option_count')

    def _compute_option_count(self):
        for textile_set in self:
            textile_set.option_count = len(textile_set.option_ids)

    @api.depends('product_tmpl_id.product_template_image_ids')
    def _compute_product_media_count(self):
        for textile_set in self:
            textile_set.product_media_count = len(textile_set.product_tmpl_id.product_template_image_ids)

    def action_open_combo_product(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.product_tmpl_id.display_name,
            'res_model': 'product.template',
            'res_id': self.product_tmpl_id.id,
            'view_mode': 'form',
        }

    def website_publish_button(self):
        self.ensure_one()
        return self.product_tmpl_id.website_publish_button() if self.product_tmpl_id else False

    def open_website_url(self):
        self.ensure_one()
        return self.product_tmpl_id.open_website_url() if self.product_tmpl_id else False

    def action_open_media_upload_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Add Media to Set Options',
            'res_model': 'cc.textile.set.media.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_set_id': self.id,
            },
        }

    def action_open_product_media_upload_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Set Product Images',
            'res_model': 'cc.textile.set.product.media.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_set_id': self.id,
            },
        }

    def _cc_textile_barcode_products(self):
        products = self.mapped('product_tmpl_id.product_variant_ids') | self.mapped('option_ids.product_id')
        return products._cc_textile_get_barcode_products()

    def action_open_barcode_wizard(self):
        self.ensure_one()
        products = self._cc_textile_barcode_products()
        if not products:
            return False
        return products.action_open_cc_textile_barcode_wizard()

    def action_generate_missing_barcodes(self):
        products = self._cc_textile_barcode_products()
        products._cc_textile_assign_missing_barcodes()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': _('Saved missing barcodes.'),
            },
        }

    def action_print_barcode_labels(self):
        self.ensure_one()
        products = self._cc_textile_barcode_products()
        if not products:
            return False
        return products.action_open_label_layout()

    def _cc_textile_get_website_selector_data(self):
        self.ensure_one()
        textile_set = self.sudo()
        website, sale_order = textile_set._cc_textile_get_stock_context()
        attributes = textile_set.matching_attribute_ids.sorted(
            lambda attribute: (attribute.sequence, attribute.id)
        )
        options = []
        values_by_attribute = {attribute.id: self.env['product.attribute.value'] for attribute in attributes}
        combo_items_by_product = {
            item.product_id.id: item
            for item in textile_set.combo_id.combo_item_ids
            if item.product_id
        }

        for option in textile_set.option_ids.sorted(lambda set_option: (set_option.sequence, set_option.id)):
            if not option.product_id.active or not option.product_tmpl_id.active:
                continue
            combo_item = combo_items_by_product.get(option.product_id.id)
            if not combo_item:
                continue
            try:
                option_key = json.loads(option.option_key or '{}')
            except json.JSONDecodeError:
                option_key = {}
            option_key = {
                str(attribute_id): int(value_id)
                for attribute_id, value_id in option_key.items()
                if value_id
            }
            for attribute_id, value_id in option_key.items():
                attribute_id = int(attribute_id)
                if attribute_id in values_by_attribute:
                    values_by_attribute[attribute_id] |= self.env['product.attribute.value'].browse(value_id)
            availability = option._cc_textile_get_website_availability(website, sale_order)
            options.append({
                'id': option.id,
                'name': option.name,
                'key': option_key,
                'product_id': option.product_id.id,
                'product_tmpl_id': option.product_tmpl_id.id,
                'combo_item_id': combo_item.id,
                'extra_price': combo_item.extra_price,
                'final_price': textile_set.product_tmpl_id.list_price + combo_item.extra_price,
                'available_qty': availability['available_qty'],
                'is_available': availability['is_available'],
            })

        return {
            'set_id': textile_set.id,
            'attributes': [
                {
                    'id': attribute.id,
                    'name': attribute.name,
                    'display_type': attribute.display_type,
                    'values': [
                        {
                            'id': value.id,
                            'name': value.name,
                            'html_color': value.html_color,
                        }
                        for value in values_by_attribute[attribute.id].exists().sorted(
                            lambda value: (value.sequence, value.id)
                        )
                    ],
                }
                for attribute in attributes
                if values_by_attribute[attribute.id]
            ],
            'options': options,
        }

    def _cc_textile_get_stock_context(self):
        website = self.env['website'].get_current_website()
        sale_order = self.env['sale.order']
        try:
            if request and getattr(request, 'website', False):
                website = request.website
                sale_order = request.cart
        except RuntimeError:
            pass
        return website, sale_order


class CcTextileSetOption(models.Model):
    _name = 'cc.textile.set.option'
    _description = 'Textile Set Option'
    _order = 'set_id, sequence, id'

    sequence = fields.Integer(default=10)
    set_id = fields.Many2one(
        'cc.textile.set',
        required=True,
        ondelete='cascade',
        index=True,
    )
    name = fields.Char(required=True)
    option_key = fields.Char(readonly=True, copy=False)
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Kit Product',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    is_published = fields.Boolean(
        string='Published',
        related='product_tmpl_id.is_published',
        readonly=False,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Kit Variant',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    barcode = fields.Char(
        string='Barcode',
        related='product_id.barcode',
        readonly=False,
    )
    website_url = fields.Char(
        string='Website URL',
        related='product_tmpl_id.website_url',
        readonly=True,
    )
    combo_item_id = fields.Many2one(
        'product.combo.item',
        string='Combo Item',
        compute='_compute_combo_item_id',
        store=True,
        readonly=True,
    )
    currency_id = fields.Many2one(
        'res.currency',
        related='combo_item_id.currency_id',
        readonly=True,
    )
    extra_price = fields.Float(
        string='Extra Price',
        related='combo_item_id.extra_price',
        readonly=False,
        help='Surcharge added on top of the set sales price when this option is selected.',
    )
    final_price = fields.Float(
        string='Final Price',
        compute='_compute_final_price',
        help='Set sales price plus this option extra price.',
    )
    kanban_image_128 = fields.Image(
        string='Image',
        compute='_compute_media_info',
    )
    media_count = fields.Integer(
        string='Media',
        compute='_compute_media_info',
    )
    bom_id = fields.Many2one(
        'mrp.bom',
        string='Kit BoM',
        readonly=True,
        copy=False,
        ondelete='restrict',
    )
    qty_available = fields.Float(
        string='Quantity On Hand',
        related='product_id.qty_available',
        digits='Product Unit',
    )
    sellable_qty = fields.Float(
        string='Sellable Quantity',
        related='product_id.free_qty',
        digits='Product Unit',
        help='Unreserved kit quantity available to sell now.',
    )
    component_summary = fields.Text(compute='_compute_component_summary')

    @api.depends('set_id.combo_id.combo_item_ids.product_id', 'product_id')
    def _compute_combo_item_id(self):
        for option in self:
            combo_item = option.set_id.combo_id.combo_item_ids.filtered(
                lambda item: item.product_id == option.product_id
            )[:1]
            option.combo_item_id = combo_item

    @api.depends('set_id.list_price', 'extra_price')
    def _compute_final_price(self):
        for option in self:
            option.final_price = option.set_id.list_price + option.extra_price

    @api.depends('product_tmpl_id.image_128', 'product_tmpl_id.product_template_image_ids.image_128')
    def _compute_media_info(self):
        for option in self:
            template = option.product_tmpl_id
            media = template.product_template_image_ids.filtered('image_128')[:1]
            option.kanban_image_128 = media.image_128 or template.image_128
            option.media_count = len(template.product_template_image_ids)

    def _compute_component_summary(self):
        for option in self:
            if not option.bom_id:
                option.component_summary = False
                continue
            option.component_summary = '\n'.join(
                '%s x %s' % (line.product_qty, line.product_id.display_name)
                for line in option.bom_id.bom_line_ids
            )

    def action_open_media_upload_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Add Media to Set Option',
            'res_model': 'cc.textile.set.media.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_set_id': self.set_id.id,
                'default_option_ids': self.ids,
            },
        }

    def action_open_website_url(self):
        self.ensure_one()
        return self.product_tmpl_id.open_website_url() if self.product_tmpl_id else False

    def action_open_barcode_wizard(self):
        self.ensure_one()
        return self.product_id.action_open_cc_textile_barcode_wizard() if self.product_id else False

    def action_print_barcode_label(self):
        self.ensure_one()
        return self.product_id.action_open_label_layout() if self.product_id else False

    def _cc_textile_get_website_availability(self, website, sale_order):
        self.ensure_one()
        product = self.product_id
        max_quantity = product._get_max_quantity(website, sale_order) if website else None
        if max_quantity is None:
            available_qty = website._get_product_available_qty(product.sudo()) if website else product.sudo().free_qty
        else:
            available_qty = max_quantity
        available_qty = float_round(max(available_qty, 0.0), precision_digits=0, rounding_method='DOWN')
        return {
            'available_qty': available_qty,
            'is_available': available_qty > 0,
        }
