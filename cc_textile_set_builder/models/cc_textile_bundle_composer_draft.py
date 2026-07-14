from odoo import fields, models


class CcTextileBundleComposerDraft(models.Model):
    """Saved bundle-composer screen state.

    The payload is a versioned JSON snapshot of the OWL client state
    (``{"v": 2, ...}``) so an unfinished bundle can be reopened later and
    continued exactly where it was left. Once the bundle is created from a
    draft the record flips to ``done`` and keeps a link to the result.
    """

    _name = 'cc.textile.bundle.composer.draft'
    _description = 'Bundle Composer Draft'
    _order = 'write_date desc'

    name = fields.Char(required=True)
    user_id = fields.Many2one('res.users', string='Saved By',
                              default=lambda self: self.env.uid, index=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    payload = fields.Json()
    state = fields.Selection(
        [('draft', 'Draft'), ('done', 'Created')],
        default='draft', required=True, index=True,
    )
    bundle_id = fields.Many2one('cc.textile.bundle', string='Created Bundle',
                                ondelete='set null')

    def action_open_in_composer(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'cc_textile_bundle_composer',
            'name': self.name,
            'context': {'cc_bc_draft_id': self.id},
        }
