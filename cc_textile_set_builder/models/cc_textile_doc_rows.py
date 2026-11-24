from odoo import api, fields, models

from .cc_textile_bundle import cc_textile_extract_design_no


class CcTextileBundle(models.Model):
    _inherit = 'cc.textile.bundle'

    @api.model
    def _cc_textile_doc_row(self, product, qty, amount, name=''):
        """One line of a textile bill (invoice, quotation, small bill, slip).

        ``{hsn, description, design_no, size, colours, pcs, rate, amount,
        is_kit}``. A bundle/set is described by its bundle template
        ("3pcs suit set"), counted in pieces (outfits) and priced per piece;
        any other product prints its own name and quantity.
        """
        product = product.sudo()
        template = product.product_tmpl_id
        kit = template.cc_textile_bundle_id
        hsn = template['l10n_in_hsn_code'] if 'l10n_in_hsn_code' in template._fields else ''
        if kit:
            pcs = qty * kit._cc_textile_piece_count()
            row = {
                'description': kit.cc_textile_template_id.name or name or template.name,
                'design_no': kit.design_no or '',
                'size': kit.size_range or kit.size_names or '',
                'colours': kit.colour_names or '',
            }
        else:
            pcs = qty
            colour_attr, size_attr = self.env['cc.textile.bundle.composer']._cc_textile_axis_attributes()
            ptavs = product.product_template_attribute_value_ids
            row = {
                'description': name or template.name or '',
                # Only a garment (a variant with colour/size) carries a design.
                'design_no': (cc_textile_extract_design_no(template.name or '') or '') if ptavs else '',
                'size': ', '.join(ptavs.filtered(lambda v: v.attribute_id == size_attr).mapped('name')),
                'colours': ', '.join(ptavs.filtered(lambda v: v.attribute_id == colour_attr).mapped('name')),
            }
        row.update({
            'hsn': hsn or '',
            'pcs': pcs,
            'rate': amount / pcs if pcs else 0.0,
            'amount': amount,
            'is_kit': bool(kit),
        })
        return row


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    cc_textile_kit_id = fields.Many2one(
        'cc.textile.bundle', related='product_id.product_tmpl_id.cc_textile_bundle_id',
        string='Textile Kit',
    )
    cc_textile_design_no = fields.Char(related='cc_textile_kit_id.design_no', string='Design No')
    cc_textile_size_names = fields.Char(related='cc_textile_kit_id.size_names', string='Sizes')
    cc_textile_pcs_qty = fields.Float(
        string='Pcs',
        compute='_compute_cc_textile_pcs_qty',
        store=True,
        digits='Product Unit',
        help='Pieces billed: quantity x pieces in one bundle/set.',
    )

    @api.depends('product_id', 'quantity')
    def _compute_cc_textile_pcs_qty(self):
        for line in self:
            kit = line.sudo().cc_textile_kit_id
            line.cc_textile_pcs_qty = (
                line.quantity * kit._cc_textile_piece_count() if kit and line.display_type == 'product' else 0.0
            )
