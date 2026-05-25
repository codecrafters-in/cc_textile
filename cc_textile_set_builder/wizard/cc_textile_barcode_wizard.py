from odoo import _, api, fields, models
from odoo.fields import Command
from odoo.exceptions import UserError


class CcTextileBarcodeWizard(models.TransientModel):
    _name = 'cc.textile.barcode.wizard'
    _description = 'Textile Product Barcodes and Labels'

    product_ids = fields.Many2many('product.product', string='Barcode Products')
    line_ids = fields.One2many('cc.textile.barcode.wizard.line', 'wizard_id', string='Barcodes')
    product_count = fields.Integer(string='Products', compute='_compute_counts')
    missing_count = fields.Integer(string='Need Barcode', compute='_compute_counts')
    label_quantity = fields.Integer(string='Label Quantity', default=1)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        products = self.env['product.product'].browse(self.env.context.get('default_product_ids') or [])
        products = products._cc_textile_get_barcode_products()
        values['product_ids'] = [Command.set(products.ids)]
        values['line_ids'] = [
            Command.create(self._prepare_line_values(product))
            for product in products.sorted(lambda product: (product.display_name, product.id))
        ]
        return values

    @api.depends('line_ids.status')
    def _compute_counts(self):
        for wizard in self:
            wizard.product_count = len(wizard.line_ids)
            wizard.missing_count = len(wizard.line_ids.filtered(lambda line: line.status in ('needs_barcode', 'needs_review')))

    def _prepare_line_values(self, product):
        needs_change = product._cc_textile_can_regenerate_barcode()
        if not product.barcode:
            status = 'needs_barcode'
        elif needs_change:
            status = 'needs_review'
        else:
            status = 'ready'
        return {
            'product_id': product.id,
            'existing_barcode': product.barcode,
            'new_barcode': product._cc_textile_next_available_barcode() if needs_change else False,
            'status': status,
            'include': needs_change,
        }

    def _selected_lines(self):
        lines = self.line_ids.filtered('include')
        if not lines:
            raise UserError(_('Select at least one product.'))
        return lines

    def action_save_barcodes(self):
        self.ensure_one()
        saved_lines = self._write_selected_barcodes(self._selected_lines())
        self._refresh_lines()
        message = _('Saved selected barcodes.') if saved_lines else _('No barcode changes to save.')
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success' if saved_lines else 'info',
                'message': message,
                'next': self._action_reload(),
            },
        }

    def action_print_labels(self):
        self.ensure_one()
        return self._label_action_for_lines(self._selected_lines())

    def action_save_and_print_labels(self):
        self.ensure_one()
        selected_lines = self._selected_lines()
        self._write_selected_barcodes(selected_lines)
        self._refresh_lines()
        return self._label_action_for_lines(selected_lines)

    def _write_selected_barcodes(self, lines):
        Product = self.env['product.product'].sudo()
        ProductUom = self.env['product.uom'].sudo()
        seen_barcodes = set()
        saved_lines = self.env['cc.textile.barcode.wizard.line']
        for line in lines:
            barcode = (line.new_barcode or '').strip().upper()
            if not barcode and line.product_id.barcode:
                continue
            if not barcode:
                raise UserError(_('Add a barcode for %s.', line.product_id.display_name))
            if barcode in seen_barcodes:
                raise UserError(_('Barcode %s is used more than once in this wizard.', barcode))
            seen_barcodes.add(barcode)
            duplicate = Product.search([('barcode', '=', barcode), ('id', '!=', line.product_id.id)], limit=1)
            if duplicate:
                raise UserError(_('Barcode %(barcode)s is already assigned to %(product)s.', barcode=barcode, product=duplicate.display_name))
            if ProductUom.search_count([('barcode', '=', barcode)], limit=1):
                raise UserError(_('Barcode %s is already used on a unit of measure.', barcode))
            line.product_id.with_context(cc_textile_generated_barcode_write=True).write({
                'barcode': barcode,
                'cc_textile_auto_barcode': True,
            })
            line.existing_barcode = barcode
            saved_lines |= line
        return saved_lines

    def _label_action_for_lines(self, lines):
        if self.label_quantity <= 0:
            raise UserError(_('Label quantity must be positive.'))
        missing_products = lines.mapped('product_id').filtered(lambda product: not product.barcode)
        if missing_products:
            raise UserError(_('Save a barcode before printing labels for %s.', missing_products[0].display_name))
        action = lines.mapped('product_id').action_open_label_layout()
        action['context'] = dict(action.get('context', {}), default_custom_quantity=self.label_quantity)
        return action

    def _refresh_lines(self):
        for line in self.line_ids:
            product = line.product_id
            needs_change = product._cc_textile_can_regenerate_barcode()
            line.existing_barcode = product.barcode
            line.new_barcode = product._cc_textile_next_available_barcode() if needs_change else False
            if not product.barcode:
                line.status = 'needs_barcode'
            elif needs_change:
                line.status = 'needs_review'
            else:
                line.status = 'ready'
            line.include = needs_change

    def _action_reload(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'views': [(False, 'form')],
            'view_mode': 'form',
            'target': 'new',
        }


class CcTextileBarcodeWizardLine(models.TransientModel):
    _name = 'cc.textile.barcode.wizard.line'
    _description = 'Manage Textile Product Barcode'
    _order = 'product_id'

    wizard_id = fields.Many2one(
        'cc.textile.barcode.wizard',
        required=True,
        ondelete='cascade',
    )
    product_id = fields.Many2one('product.product', string='Product', required=True, readonly=True)
    existing_barcode = fields.Char(string='Current Barcode', readonly=True)
    new_barcode = fields.Char(string='New Barcode')
    status = fields.Selection(
        [('needs_barcode', 'Needs Barcode'), ('needs_review', 'Needs Review'), ('ready', 'Ready')],
        required=True,
        readonly=True,
    )
    include = fields.Boolean(string='Select', default=True)
