from odoo import _, models
from odoo.exceptions import UserError

SYNC_CTX = 'cc_textile_active_sync'


class CcTextileBundle(models.Model):
    _inherit = 'cc.textile.bundle'

    def write(self, vals):
        result = super().write(vals)
        if 'active' in vals and not self.env.context.get(SYNC_CTX):
            self._cc_textile_sync_active(bool(vals['active']))
        return result

    def _cc_textile_sync_active(self, active):
        """Archiving a kit must also take its product off the website and out
        of sales; archiving a bundle also archives its sets that no other
        active bundle uses. Unarchiving brings them back."""
        kits = self.sudo().with_context(active_test=False, **{SYNC_CTX: True})
        bundles = kits.filtered(lambda kit: kit.kind == 'bundle')
        sets = self.browse()
        if bundles:
            sets = kits.search([
                ('kind', '=', 'set'),
                ('product_id', 'in', bundles.line_ids.product_id.ids),
                ('active', '!=', active),
            ])
            if not active and sets:
                used_elsewhere = self.env['cc.textile.bundle.line'].sudo().search([
                    ('product_id', 'in', sets.product_id.ids),
                    ('bundle_id.kind', '=', 'bundle'),
                    ('bundle_id.active', '=', True),
                    ('bundle_id', 'not in', bundles.ids),
                ]).product_id
                sets = sets.filtered(lambda kit: kit.product_id not in used_elsewhere)
            sets.write({'active': active})
        templates = (kits | sets).product_tmpl_id.filtered(lambda t: t.active != active)
        try:
            templates.with_context(**{SYNC_CTX: True}).write({'active': active})
        except UserError:
            if active:
                raise
            # Odoo refuses to archive a kit still on open sale orders (its
            # "bills of materials" message means nothing to sales staff).
            orders = self.env['sale.order.line'].sudo().search([
                ('product_id', 'in', templates.product_variant_ids.ids),
                ('state', 'in', ('draft', 'sent', 'sale')),
            ]).order_id
            raise UserError(_(
                '%(kits)s cannot be archived yet: it is on open sale orders '
                '(%(orders)s). Deliver and invoice them, or cancel them, first.',
                kits=', '.join(kits.mapped('name')),
                orders=', '.join(orders.mapped('name')) or _('not delivered/invoiced'),
            )) from None


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    def write(self, vals):
        result = super().write(vals)
        if 'active' in vals and not self.env.context.get(SYNC_CTX):
            kits = self.sudo().with_context(active_test=False).cc_textile_bundle_id
            kits = kits.filtered(lambda kit: kit.active != bool(vals['active']))
            if kits:
                # Same path as archiving the kit itself: its sets follow.
                kits.with_context(**{SYNC_CTX: False}).write({'active': vals['active']})
        return result
