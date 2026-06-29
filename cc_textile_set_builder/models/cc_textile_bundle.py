import json

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_amount


class CcTextileBundle(models.Model):
    _name = 'cc.textile.bundle'
    _description = 'Textile Bundle'
    _order = 'id desc'

    name = fields.Char(required=True)
    code = fields.Char(required=True, copy=False, index=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Bundle Product',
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
        string='Bundle Barcode',
        related='product_id.barcode',
        readonly=False,
    )
    image_1920 = fields.Image(
        string='Bundle Image',
        related='product_tmpl_id.image_1920',
        readonly=False,
    )
    product_media_count = fields.Integer(
        string='Bundle Media',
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
    product_id = fields.Many2one(
        'product.product',
        string='Bundle Variant',
        readonly=True,
        copy=False,
        ondelete='restrict',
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
    line_ids = fields.One2many('cc.textile.bundle.line', 'bundle_id', string='Products')
    line_count = fields.Integer(compute='_compute_line_count')
    component_summary = fields.Text(compute='_compute_component_summary')

    def _compute_line_count(self):
        for bundle in self:
            bundle.line_count = len(bundle.line_ids)

    @api.depends('product_tmpl_id.product_template_image_ids')
    def _compute_product_media_count(self):
        for bundle in self:
            bundle.product_media_count = len(bundle.product_tmpl_id.product_template_image_ids)

    def _compute_component_summary(self):
        for bundle in self:
            bundle.component_summary = '\n'.join(
                '%s x %s' % (line.quantity, line.product_id.display_name)
                for line in bundle.line_ids.sorted('sequence')
            )

    @api.model
    def _cc_textile_format_matrix_qty(self, qty):
        return '%g' % qty

    def _cc_textile_component_rows(self):
        """Ordered component breakdown for this kit/bundle.

        Each row is a dict with the component product, the quantity included in
        one bundle and the component's own sale price. Shared by the sale order
        line description, the website cart and the tablet sales screen so every
        surface shows the same "what's inside" data.
        """
        self.ensure_one()
        rows = []
        for line in self.line_ids.sorted('sequence'):
            product = line.product_id
            rows.append({
                'product_id': product.id,
                'name': product.with_context(display_default_code=False).display_name,
                'quantity': line.quantity,
                'price_unit': product.lst_price,
            })
        return rows

    def _cc_textile_component_description_lines(self, currency=None):
        """Human-readable component lines, e.g. ``5 x Cotton Saree (Red) @ ₹200.00``.

        When ``currency`` is supplied each line is suffixed with the component's
        own sale price formatted in that currency; otherwise only the quantity
        and product name are returned.
        """
        self.ensure_one()
        lines = []
        for row in self._cc_textile_component_rows():
            text = '%s x %s' % (
                self._cc_textile_format_matrix_qty(row['quantity']),
                row['name'],
            )
            if currency is not None:
                text += ' @ %s' % format_amount(self.env, row['price_unit'], currency)
            lines.append(text)
        return lines

    def _cc_textile_component_payload(self, currency):
        """Component breakdown as JSON-friendly dicts for the tablet sales UI."""
        self.ensure_one()
        return [
            {
                'name': row['name'],
                'quantity': row['quantity'],
                'price_unit': row['price_unit'],
                'price_unit_display': format_amount(self.env, row['price_unit'], currency),
            }
            for row in self._cc_textile_component_rows()
        ]

    @api.model
    def _cc_textile_line_attribute_values(self, line):
        """Map attribute -> attribute value for a bundle line component.

        Regular variants expose their attributes directly; set option kit
        products are single-variant templates, so their color/size comes from
        the generating set option's ``option_key``.
        """
        values_by_attribute = {
            ptav.attribute_id: ptav.product_attribute_value_id
            for ptav in line.product_id.product_template_attribute_value_ids
        }
        if values_by_attribute:
            return values_by_attribute

        option = line.product_id.product_tmpl_id.cc_textile_set_option_id
        if not option:
            return {}
        try:
            option_key = json.loads(option.option_key or '{}')
        except ValueError:
            return {}
        value_ids = [int(value_id) for value_id in option_key.values() if value_id]
        values = self.env['product.attribute.value'].browse(value_ids).exists()
        return {value.attribute_id: value for value in values}

    def _cc_textile_get_website_matrix_data(self):
        """Return a "size by colour" matrix for the website bundle summary.

        The colour attribute (``display_type == 'color'``) is the column axis and
        the attribute that actually differentiates the components -- the
        non-colour attribute with the most distinct values, e.g. Size -- is the
        row axis. Attributes that are constant across the whole bundle (e.g. a
        single Brand) carry no matrix information and never become an axis, so
        they can't hide the size breakdown. Lines without both axis values are
        listed separately in ``extras``. Returns an empty dict when the bundle
        components carry no variant attributes at all.
        """
        self.ensure_one()
        lines = self.line_ids.sorted('sequence')

        line_values = []
        lines_per_attribute = {}
        for line in lines:
            values_by_attribute = self._cc_textile_line_attribute_values(line)
            line_values.append((line, values_by_attribute))
            for attribute in values_by_attribute:
                lines_per_attribute.setdefault(attribute, 0)
                lines_per_attribute[attribute] += 1

        if not lines_per_attribute:
            return {}

        def ordered_values(attribute):
            values = {
                values_by_attribute[attribute]
                for _line, values_by_attribute in line_values
                if attribute in values_by_attribute
            }
            return sorted(values, key=lambda value: (value.sequence, value.id))

        def distinct_count(attribute):
            return len(ordered_values(attribute))

        def most_informative(attributes):
            """Most differentiating attribute (most distinct values first)."""
            return sorted(
                attributes,
                key=lambda attribute: (
                    -distinct_count(attribute),
                    -lines_per_attribute[attribute],
                    attribute.sequence,
                    attribute.id,
                ),
            )[0] if attributes else None

        colour_attribute = most_informative([
            attribute for attribute in lines_per_attribute
            if attribute.display_type == 'color'
        ])
        if colour_attribute is not None:
            # Size by colours: colour on the columns, the most-varying non-colour
            # attribute (e.g. Size) on the rows. Constant attributes are skipped.
            col_attribute = colour_attribute
            row_attribute = most_informative([
                attribute for attribute in lines_per_attribute
                if attribute != colour_attribute and distinct_count(attribute) > 1
            ])
        else:
            # No colour attribute: fall back to the two attributes that best
            # differentiate the components, the most varied one as the columns.
            varying = [a for a in lines_per_attribute if distinct_count(a) > 1]
            ranked = sorted(
                varying or list(lines_per_attribute),
                key=lambda a: (-distinct_count(a), -lines_per_attribute[a], a.sequence, a.id),
            )
            col_attribute = ranked[0]
            row_attribute = ranked[1] if len(ranked) > 1 else None

        cell_qty = {}
        extra_lines = []
        for line, values_by_attribute in line_values:
            col_value = values_by_attribute.get(col_attribute)
            row_value = values_by_attribute.get(row_attribute) if row_attribute else None
            if not col_value or (row_attribute and not row_value):
                extra_lines.append(line)
                continue
            key = (row_value.id if row_value else 0, col_value.id)
            cell_qty[key] = cell_qty.get(key, 0.0) + line.quantity

        used_column_ids = {col_id for _row_id, col_id in cell_qty}
        used_row_ids = {row_id for row_id, _col_id in cell_qty}
        columns = [value for value in ordered_values(col_attribute) if value.id in used_column_ids]
        rows = (
            [value for value in ordered_values(row_attribute) if value.id in used_row_ids]
            if row_attribute
            else [None]
        )
        if not columns:
            return {}

        def cell(row_value, col_value):
            qty = cell_qty.get((row_value.id if row_value else 0, col_value.id), 0.0)
            return {
                'qty': qty,
                'label': self._cc_textile_format_matrix_qty(qty) if qty else '',
            }

        total_qty = sum(line.quantity for line in lines)
        return {
            'col_attribute': col_attribute.name,
            'row_attribute': row_attribute.name if row_attribute else '',
            'columns': [value.name for value in columns],
            'rows': [
                {
                    'name': row_value.name if row_value else '',
                    'cells': [cell(row_value, col_value) for col_value in columns],
                }
                for row_value in rows
            ],
            'extras': [
                {
                    'name': line.product_id.display_name,
                    'qty': line.quantity,
                    'label': self._cc_textile_format_matrix_qty(line.quantity),
                }
                for line in extra_lines
            ],
            'total': {
                'qty': total_qty,
                'label': self._cc_textile_format_matrix_qty(total_qty),
            },
        }

    def action_open_bundle_product(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.product_tmpl_id.display_name,
            'res_model': 'product.template',
            'res_id': self.product_tmpl_id.id,
            'view_mode': 'form',
        }

    def action_open_product_media_upload_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Bundle Product Images',
            'res_model': 'cc.textile.bundle.product.media.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_bundle_id': self.id,
            },
        }

    def _cc_textile_barcode_products(self):
        return self.mapped('product_id')._cc_textile_get_barcode_products()

    def action_open_barcode_wizard(self):
        self.ensure_one()
        return self.product_id.action_open_cc_textile_barcode_wizard() if self.product_id else False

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
        return self.product_id.action_open_label_layout() if self.product_id else False

    def website_publish_button(self):
        self.ensure_one()
        return self.product_tmpl_id.website_publish_button() if self.product_tmpl_id else False

    def open_website_url(self):
        self.ensure_one()
        return self.product_tmpl_id.open_website_url() if self.product_tmpl_id else False


class CcTextileBundleLine(models.Model):
    _name = 'cc.textile.bundle.line'
    _description = 'Textile Bundle Product'
    _order = 'bundle_id, sequence, id'

    sequence = fields.Integer(default=10)
    bundle_id = fields.Many2one(
        'cc.textile.bundle',
        required=True,
        ondelete='cascade',
        index=True,
    )
    product_id = fields.Many2one(
        'product.product',
        string='Product',
        required=True,
        ondelete='restrict',
    )
    product_tmpl_id = fields.Many2one(
        related='product_id.product_tmpl_id',
        string='Product Template',
        store=True,
    )
    is_published = fields.Boolean(
        string='Published',
        related='product_tmpl_id.is_published',
        readonly=False,
    )
    kanban_image_128 = fields.Image(
        string='Image',
        compute='_compute_media_info',
    )
    media_count = fields.Integer(
        string='Media',
        compute='_compute_media_info',
    )
    quantity = fields.Float(default=1.0, digits='Product Unit', required=True)

    @api.depends('product_tmpl_id.image_128', 'product_tmpl_id.product_template_image_ids.image_128')
    def _compute_media_info(self):
        for line in self:
            template = line.product_tmpl_id
            media = template.product_template_image_ids.filtered('image_128')[:1]
            line.kanban_image_128 = media.image_128 or template.image_128
            line.media_count = len(template.product_template_image_ids)

    @api.constrains('quantity')
    def _check_quantity(self):
        for line in self:
            if line.quantity <= 0:
                raise ValidationError(_('Bundle product quantity must be greater than zero.'))

    def write(self, vals):
        result = super().write(vals)
        if {'quantity', 'product_id', 'sequence'} & set(vals):
            self._sync_bom_line_quantity()
        return result

    def _sync_bom_line_quantity(self):
        for line in self:
            bom = line.bundle_id.bom_id
            if not bom or not line.product_id:
                continue

            bom_line = line._get_matching_bom_line()
            bom_values = {
                'product_id': line.product_id.id,
                'product_qty': line.quantity,
                'product_uom_id': line.product_id.uom_id.id,
                'sequence': line.sequence,
            }
            if bom_line:
                bom_line.write(bom_values)
            else:
                self.env['mrp.bom.line'].create({
                    **bom_values,
                    'bom_id': bom.id,
                })

    def _get_matching_bom_line(self):
        self.ensure_one()
        bom_lines = self.bundle_id.bom_id.bom_line_ids.filtered(
            lambda bom_line: bom_line.product_id == self.product_id
        )
        return bom_lines.filtered(lambda bom_line: bom_line.sequence == self.sequence)[:1] or bom_lines[:1]
