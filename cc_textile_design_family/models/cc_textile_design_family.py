from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Website row order and heading in one place. Dict order is the reading order.
KIND_HEADINGS = {'colour': 'Colour', 'size': 'Size', 'other': 'Option'}

# A row of one is a square linking to the page you are already on. Checked
# after visibility filtering, so a sibling hidden from this customer counts.
MIN_WEBSITE_MEMBERS = 2

# Hard cap so a mis-built group cannot turn one product page into a
# hundred-image page.
MAX_WEBSITE_MEMBERS = 24


class CcTextileDesignFamily(models.Model):
    """Anchor holding products that are the same design.

    Deliberately empty: it exists only so that every member can reach every
    other member without storing reciprocal links. Everything a person edits
    lives on the member lines, which is why this model has no views -- the
    whole group is edited from any of its products' forms.
    """

    _name = 'cc.textile.design.family'
    _description = 'Textile Design Family'

    member_ids = fields.One2many('cc.textile.design.member', 'family_id')

    def _cc_textile_cover_product(self):
        """The one product that stands for this design in shop listings.

        Siblings are the same design in another colour or size, so listing all
        of them fills the grid with near-identical cards. Exactly one member is
        the "cover": the first in the hand-set order (the drag handles on the
        product form), skipping ones that are archived or unpublished so that
        unpublishing the cover promotes the next sibling instead of dropping
        the whole design out of the shop.

        Deliberately decided from ``active``/``is_published`` and never from
        ``website_published``: the answer is stored on the product, and
        ``website_published`` is a non-stored field that varies per website.
        A design group whose members are split across websites is not a case
        this handles -- the cover wins on every website.
        """
        self.ensure_one()
        # Sorted explicitly rather than relying on _order: a sequence written
        # earlier in the same transaction is not yet reflected in the DB read.
        templates = self.member_ids.sorted('sequence').product_tmpl_id
        live = templates.filtered(lambda tmpl: tmpl.active and tmpl.is_published)
        return (live or templates)[:1]


class CcTextileDesignMember(models.Model):
    _name = 'cc.textile.design.member'
    _description = 'Textile Design Member'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    family_id = fields.Many2one(
        'cc.textile.design.family', required=True, ondelete='cascade', index=True,
    )
    product_tmpl_id = fields.Many2one(
        'product.template',
        string='Product',
        required=True,
        ondelete='cascade',
        index=True,
    )
    kind = fields.Selection(
        [(kind, heading) for kind, heading in KIND_HEADINGS.items()],
        string='Differs By',
        default='colour',
        required=True,
        help='Which row this product appears in on the website.',
    )
    value_label = fields.Char(
        string='Value',
        help='What sets this product apart, e.g. "Pink" or "XL". Filled from '
             'the product when it can be detected, and never overwritten '
             'afterwards.',
    )
    value_swatch = fields.Char(
        string='Colour',
        help='Shown when the product has no image.',
    )
    image_128 = fields.Image(related='product_tmpl_id.image_128', readonly=True)
    is_cover = fields.Boolean(
        string='In Shop',
        related='product_tmpl_id.cc_textile_design_is_cover',
        readonly=True,
        help='Ticked on the one product of the group that appears in the shop '
             'grid, the search and the homepage snippets. Drag a row to the '
             'top to make it the one; unpublishing it passes the tick to the '
             'next published row.',
    )

    _product_uniq = models.Constraint(
        'unique (family_id, product_tmpl_id, kind)',
        'This product is already in this design group for that row.',
    )

    @api.constrains('family_id', 'product_tmpl_id')
    def _check_one_family_per_product(self):
        # The product form reaches the group through one product -> one family,
        # so a product spread over two groups would show a different list here
        # than on the website.
        for member in self:
            others = member.product_tmpl_id.cc_textile_design_member_ids - member
            if others.family_id - member.family_id:
                raise ValidationError(_(
                    '%s is already linked to another design group. Remove it '
                    'there first.', member.product_tmpl_id.display_name,
                ))

    @api.model_create_multi
    def create(self, vals_list):
        members = super().create(vals_list)
        members._cc_textile_fill_missing_values()
        return members

    def unlink(self):
        families = self.family_id
        result = super().unlink()
        families.filtered(lambda family: not family.member_ids).unlink()
        return result

    @api.onchange('product_tmpl_id', 'kind')
    def _onchange_product_tmpl_id(self):
        self._cc_textile_fill_missing_values()

    def _cc_textile_fill_missing_values(self):
        """Derive the value and colour from the product, for blanks only.

        Never overwrites what was typed: auto-detection can say "Pink", never
        "Blush Pink".
        """
        for member in self:
            # A line starts life with no product: the onchange fires on the
            # default kind before anything is picked.
            if not member.product_tmpl_id:
                continue
            if member.value_label and member.value_swatch:
                continue
            label, swatch = member.product_tmpl_id._cc_textile_design_auto_value(member.kind)
            if not member.value_label and label:
                member.value_label = label
            if not member.value_swatch and swatch:
                member.value_swatch = swatch
        return True
