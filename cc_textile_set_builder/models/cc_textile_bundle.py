import json
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import format_amount

COLOUR_ATTRIBUTE_RE = re.compile(r'colou?r', re.IGNORECASE)

# Swatch colours for the website bundle matrix. Attribute values normally carry
# their own ``html_color``; textile colour names are rarely set up that way, so
# the common ones fall back to this map before the swatch is dropped entirely.
COLOUR_SWATCHES = {
    'beige': '#f5f5dc',
    'black': '#000000',
    'blue': '#1f4e9c',
    'brown': '#8b5a2b',
    'clay': '#b66a50',
    'cream': '#fffdd0',
    'firozi': '#00a3a3',
    'gold': '#d4af37',
    'green': '#2e7d32',
    'grey': '#808080',
    'gray': '#808080',
    'maroon': '#800000',
    'mustard': '#d4a017',
    'navy': '#000080',
    'olive': '#808000',
    'orange': '#ed7014',
    'peach': '#ffcba4',
    'pink': '#ff8da1',
    'purple': '#6a0dad',
    'red': '#d32f2f',
    'rust': '#b7410e',
    'sky blue': '#87ceeb',
    'teal': '#008080',
    'white': '#ffffff',
    'wine': '#722f37',
    'yellow': '#f5c518',
}

# Design-number extraction (kept local: set_builder must not depend on the
# website watermark module). Mirrors ``cc_textile_design_code`` there.
_TOKEN_SPLIT_RE = re.compile(r"[\s,;|]+")
_TRIM_RE = re.compile(r"^[^\w]+|[^\w]+$")
_DIGIT_RUN_RE = re.compile(r"\d+")
_MIN_DESIGN_DIGITS = 3
_DESIGN_PREFIX_RE = re.compile(r"^\s*(?:Design|Set)\s+(\S+)", re.IGNORECASE)


def cc_textile_extract_design_no(name):
    """Return the design number inside ``name``, or '' when it has none.

    An explicit "Design 101 ..." / "Set 101 ..." prefix wins. Otherwise the
    first token holding a run of >= 3 digits is used, then the first token
    with any digit.
    """
    match = _DESIGN_PREFIX_RE.match(name or "")
    if match:
        token = _TRIM_RE.sub("", match.group(1))
        if token:
            return token
    numbered = []
    for raw_token in _TOKEN_SPLIT_RE.split(name or ""):
        token = _TRIM_RE.sub("", raw_token)
        if token and _DIGIT_RUN_RE.search(token):
            numbered.append(token)
    if not numbered:
        return ""
    for token in numbered:
        if max(len(run) for run in _DIGIT_RUN_RE.findall(token)) >= _MIN_DESIGN_DIGITS:
            return token
    return numbered[0]


class CcTextileBundle(models.Model):
    _name = 'cc.textile.bundle'
    _description = 'Textile Bundle'
    _order = 'id desc'

    name = fields.Char(required=True)
    code = fields.Char(required=True, copy=False, index=True)
    design_no = fields.Char(
        string='Design No',
        index=True,
        copy=False,
        help="Design number shared by the bundle, its sets and garments.",
    )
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
    price_per_set = fields.Monetary(
        string='Price / Set',
        currency_field='currency_id',
        compute='_compute_price_per_set',
        store=True,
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
    size_names = fields.Char(
        string='Sizes',
        readonly=True,
        copy=False,
        help='Sizes of the garments in this kit, e.g. "M, L, XL". Kept up to '
             'date by the bundle builder.',
    )
    size_range = fields.Char(
        string='Size Range',
        readonly=True,
        copy=False,
        help='Sizes as printed on bills: "M to XXL" for a continuous run.',
    )
    colour_names = fields.Char(
        string='Colours',
        readonly=True,
        copy=False,
        help='Colours of the garments in this kit, e.g. "Pink, Blue".',
    )
    stock_by_location = fields.Char(
        string='Stock by Location',
        compute='_compute_stock_by_location',
        help='Complete kits in each internal location, e.g. "WH/Stock 10 · Godown 6".',
    )
    stock_kits_total = fields.Integer(
        string='In Stock',
        compute='_compute_stock_by_location',
        help='Complete kits over all internal locations.',
    )
    line_ids = fields.One2many('cc.textile.bundle.line', 'bundle_id', string='Products')
    line_count = fields.Integer(compute='_compute_line_count')
    component_summary = fields.Text(compute='_compute_component_summary')
    kind = fields.Selection(
        [('bundle', 'Bundle'), ('set', 'Set')],
        string='Kit Type',
        default='bundle',
        required=True,
        index=True,
        help="Bundle = a kit whose components are sets (top level, sold whole).\n"
             "Set = a kit of individual garments (kurti/bottom/dupatta) that is a member of a bundle.",
    )
    member_set_ids = fields.Many2many(
        'cc.textile.bundle',
        string='Member Sets',
        compute='_compute_member_set_ids',
        help="Sets contained in this bundle (resolved from the bundle's components).",
    )
    member_set_count = fields.Integer(compute='_compute_member_set_ids')
    cc_textile_template_id = fields.Many2one(
        'cc.textile.bundle.template',
        string='Built From Template',
        readonly=True,
        copy=False,
        ondelete='set null',
        help="Bundle template the composer used to build this kit. Drives the "
             "website category (Bundles/Sets > template name) and lets the "
             "builder reopen the kit with its roles preselected.",
    )

    @api.depends('kind', 'product_tmpl_id.list_price', 'line_ids.quantity')
    def _compute_price_per_set(self):
        for bundle in self:
            count = bundle._cc_textile_set_count() if bundle.kind == 'bundle' else 0
            bundle.price_per_set = (bundle.list_price / count) if count > 0 else 0.0

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('code'):
                vals['code'] = self.env['ir.sequence'].next_by_code('cc.textile.bundle') or _('New')
            if not vals.get('design_no') and vals.get('name'):
                vals['design_no'] = cc_textile_extract_design_no(vals['name']) or False
        return super().create(vals_list)

    def copy(self, default=None):
        raise UserError(_(
            "A bundle can't be copied directly. "
            "Use \"Duplicate in Builder\" to start a new bundle from this one."
        ))

    def _compute_line_count(self):
        for bundle in self:
            bundle.line_count = len(bundle.line_ids)

    def _cc_textile_pieces_per_kit(self):
        """Garment pieces in ONE unit of this kit: ``{variant_id: qty}``.

        Read from the lines (bundle -> set kits -> garments), not by
        exploding the BoM, so a list page stays cheap.
        """
        self.ensure_one()
        pieces = {}
        for line in self.line_ids:
            kit = line.product_id.product_tmpl_id.cc_textile_bundle_id
            if self.kind == 'bundle' and kit and kit.kind == 'set':
                for set_line in kit.line_ids:
                    variant_id = set_line.product_id.id
                    pieces[variant_id] = pieces.get(variant_id, 0.0) + line.quantity * set_line.quantity
            elif line.product_id:
                pieces[line.product_id.id] = pieces.get(line.product_id.id, 0.0) + line.quantity
        return {variant_id: qty for variant_id, qty in pieces.items() if qty > 0}

    def _cc_textile_stock_rows(self):
        """``{kit_id: [{location_id, name, bundles, pieces}]}`` -- most pieces first.

        ``bundles`` = complete kits the pieces in that location make; ``pieces``
        counts this kit's garments there, loose ones included. One quant query
        for all records.
        """
        per_kit = {kit.id: kit._cc_textile_pieces_per_kit() for kit in self}
        variant_ids = {vid for pieces in per_kit.values() for vid in pieces}
        result = {kit.id: [] for kit in self}
        if not variant_ids:
            return result
        groups = self.env['stock.quant'].sudo()._read_group(
            [
                ('product_id', 'in', list(variant_ids)),
                ('location_id.usage', '=', 'internal'),
                ('quantity', '!=', 0),
            ],
            groupby=['location_id', 'product_id'],
            aggregates=['quantity:sum'],
        )
        qty_by_location = {}
        for location, product, quantity in groups:
            qty_by_location.setdefault(location, {})[product.id] = quantity
        for kit in self:
            pieces_needed = per_kit[kit.id]
            rows = []
            for location, quantities in qty_by_location.items():
                pieces = sum(quantities.get(vid, 0.0) for vid in pieces_needed)
                if pieces <= 0:
                    continue
                bundles = max(0, min(
                    int(quantities.get(vid, 0.0) / per_unit + 1e-9)
                    for vid, per_unit in pieces_needed.items()
                ))
                rows.append({
                    'location_id': location.id,
                    'name': location.complete_name or location.name,
                    'bundles': bundles,
                    'pieces': pieces,
                })
            rows.sort(key=lambda row: (-row['pieces'], row['name']))
            result[kit.id] = rows
        return result

    def _compute_stock_by_location(self):
        rows_by_kit = self._cc_textile_stock_rows()
        for kit in self:
            rows = [row for row in rows_by_kit.get(kit.id, []) if row['bundles']]
            kit.stock_by_location = ' · '.join(
                '%s %s' % (row['name'], row['bundles']) for row in rows
            )
            kit.stock_kits_total = sum(row['bundles'] for row in rows)

    def _cc_textile_refresh_attribute_names(self):
        """Store the kit's sizes and colours ("M, L, XL" / "Pink, Blue"),
        plus the printable size range ("M to XXL"), in attribute order."""
        colour_attr, size_attr = self.env['cc.textile.bundle.composer']._cc_textile_axis_attributes()
        variant_ids_by_kit = {kit.id: list(kit._cc_textile_pieces_per_kit()) for kit in self}
        # Size and colour of every variant involved, read in one go.
        all_variants = self.env['product.product'].browse(
            {vid for ids in variant_ids_by_kit.values() for vid in ids}
        )
        size_by_variant = {}
        colour_by_variant = {}
        for variant in all_variants:
            for ptav in variant.product_template_attribute_value_ids:
                if size_attr and ptav.attribute_id == size_attr:
                    size_by_variant[variant.id] = ptav.product_attribute_value_id
                elif colour_attr and ptav.attribute_id == colour_attr:
                    colour_by_variant[variant.id] = ptav.product_attribute_value_id
        Value = self.env['product.attribute.value']
        order = lambda value: (value.sequence, value.id)  # noqa: E731
        for kit in self:
            ids = variant_ids_by_kit[kit.id]
            sizes = Value.union(*[size_by_variant[vid] for vid in ids if vid in size_by_variant]).sorted(order)
            colours = Value.union(*[colour_by_variant[vid] for vid in ids if vid in colour_by_variant]).sorted(order)
            vals = {
                'size_names': ', '.join(sizes.mapped('name')) or False,
                'size_range': self._cc_textile_size_range_text(sizes) or False,
                'colour_names': ', '.join(colours.mapped('name')) or False,
            }
            changed = {key: value for key, value in vals.items() if kit[key] != value}
            if changed:
                kit.write(changed)

    @api.model
    def _cc_textile_size_range_text(self, sizes):
        """``"M to XXL"`` for 3+ consecutive sizes, else ``"M, XL"``."""
        if len(sizes) >= 3:
            ordered = sizes.attribute_id.value_ids.sorted(lambda v: (v.sequence, v.id)).ids
            positions = [ordered.index(size.id) for size in sizes if size.id in ordered]
            if len(positions) == len(sizes) and positions[-1] - positions[0] + 1 == len(positions):
                return '%s to %s' % (sizes[0].name, sizes[-1].name)
        return ', '.join(sizes.mapped('name'))

    def _cc_textile_after_kit_change(self):
        """Refresh what is derived from a kit's garments: sizes, colours, HSN."""
        self._cc_textile_refresh_attribute_names()
        self._cc_textile_fill_hsn()

    @api.depends('kind', 'line_ids.product_id')
    def _compute_member_set_ids(self):
        for bundle in self:
            sets = self.browse()
            product_ids = bundle.line_ids.product_id.ids
            if bundle.kind == 'bundle' and product_ids:
                sets = self.search([('kind', '=', 'set'), ('product_id', 'in', product_ids)])
            bundle.member_set_ids = sets
            bundle.member_set_count = len(sets)

    @api.model
    def _cc_textile_get_or_create_public_category(self, name, parent=None, cache=None):
        """Find (or create) a website category ``name`` under ``parent``.

        The ``product.public.category`` counterpart of the composer's
        ``_cc_textile_role_category``. Matching is scoped to the parent on
        purpose: the same template name lives under both ``Bundles`` and
        ``Sets``, and the model has no uniqueness constraint on ``name``.
        ``website_id`` is left empty (= all websites), matching the two
        categories shipped in ``data/product_category_data.xml``.
        """
        Category = self.env['product.public.category']
        name = (name or '').strip()
        if not name:
            return Category
        parent_id = parent.id if parent else False
        key = (name.lower(), parent_id)
        if cache is not None and key in cache:
            return cache[key]
        # ``=ilike`` narrows in SQL but still treats ``_``/``%`` as wildcards,
        # so the exact (case-insensitive) match is confirmed in Python.
        lowered = name.lower()
        category = Category.search([
            ('name', '=ilike', name),
            ('parent_id', '=', parent_id),
        ]).filtered(lambda categ: (categ.name or '').strip().lower() == lowered)[:1]
        if not category:
            values = {'name': name}
            if parent_id:
                values['parent_id'] = parent_id
            category = Category.create(values)
        if cache is not None:
            cache[key] = category
        return category

    @api.model
    def _cc_textile_create_kit(self, name, price, lines, code=None, kind='bundle',
                               categ=None, public_categs=None, publish=False,
                               company=None, assign_barcode=True, extra_product_vals=None):
        """Create a phantom-BoM kit product and its ``cc.textile.bundle`` wrapper.

        ``lines`` is a list of dicts ``{'product_id', 'quantity', 'sequence'}`` describing the
        kit components (storable ``product.product`` records). This is the single creation
        primitive shared by the bottom-up bundle build wizard and the top-down bundle composer,
        so both build kits identically. ``kind`` distinguishes a top-level bundle (lines are
        set kits) from a set (lines are individual garment variants).
        """
        company = company or self.env.company
        code = code or self.env['ir.sequence'].next_by_code('cc.textile.bundle') or _('New')
        ProductTemplate = self.env['product.template']
        Product = self.env['product.product']
        ordered = sorted(lines, key=lambda line: line.get('sequence', 0))

        bundle = self.create({
            'name': name,
            'code': code,
            'kind': kind,
            'company_id': company.id,
            'line_ids': [
                Command.create({
                    'sequence': line.get('sequence', 10),
                    'product_id': line['product_id'],
                    'quantity': line.get('quantity', 1.0) or 1.0,
                })
                for line in ordered
            ],
        })

        product_values = {
            'name': name,
            'type': 'consu',
            'is_storable': True,
            'sale_ok': True,
            # Kits are purchasable: buying a bundle/set explodes (via purchase_mrp)
            # into the underlying garment pieces on receipt.
            'purchase_ok': True,
            'allow_out_of_stock_order': False,
            'list_price': price,
            'company_id': company.id,
            'cc_textile_bundle_id': bundle.id,
        }
        if categ:
            product_values['categ_id'] = categ.id
        if public_categs is not None:
            product_values['public_categ_ids'] = [Command.set(public_categs.ids)]
        # ``is_published``, not ``website_published``: the latter is a
        # compute/inverse pair, and ``product_barcodelookup`` force-publishes any
        # product created with a website category unless ``is_published`` is
        # explicitly in the create values. Sets and pieces must stay hidden.
        if 'is_published' in ProductTemplate._fields:
            product_values['is_published'] = publish
        if extra_product_vals:
            product_values.update(extra_product_vals)

        product_template = ProductTemplate.with_context(
            skip_cc_textile_auto_barcode=True
        ).create(product_values)
        product = product_template.product_variant_id

        bom = self.env['mrp.bom'].create({
            'code': code,
            'type': 'phantom',
            'product_tmpl_id': product_template.id,
            'product_id': product.id,
            'product_qty': 1.0,
            'product_uom_id': product_template.uom_id.id,
            'company_id': company.id,
            'bom_line_ids': [
                Command.create({
                    'product_id': line['product_id'],
                    'product_qty': line.get('quantity', 1.0) or 1.0,
                    'product_uom_id': Product.browse(line['product_id']).uom_id.id,
                    'sequence': line.get('sequence', 10),
                })
                for line in ordered
            ],
        })
        bundle.write({
            'product_tmpl_id': product_template.id,
            'product_id': product.id,
            'bom_id': bom.id,
        })
        if assign_barcode:
            product._cc_textile_assign_missing_barcodes()
        if not self.env.context.get('cc_textile_skip_size_refresh'):
            bundle._cc_textile_after_kit_change()
        return bundle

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

    def _cc_textile_set_count(self):
        """Number of member sets contained in one unit of this bundle.

        A bundle's ``line_ids`` are its set-kit components, so the sum of the
        line quantities is how many sets make up one bundle (e.g. a bundle of
        4 sets returns 4). Multiply by the sold bundle quantity to get the
        total sets on an order/invoice line.
        """
        self.ensure_one()
        return sum(self.line_ids.mapped('quantity'))

    def _cc_textile_line_pieces(self, line):
        """Pieces in one unit of ``line``.

        A piece is one wearable outfit: a Kurti+Bottom+Dupatta set is 1 pc,
        a set of 2 kurtis is 2 pcs -- the highest garment quantity in the set.
        """
        kit = line.product_id.product_tmpl_id.cc_textile_bundle_id
        if self.kind == 'bundle' and kit and kit.kind == 'set':
            return max(kit.line_ids.mapped('quantity') or [1.0]) or 1.0
        return 1.0

    def _cc_textile_piece_count(self):
        """Pieces in one unit of this kit -- the shop's and the bills' "pcs".

        Unlike :meth:`_cc_textile_set_count` this looks inside each member
        set: 4 suit sets = 4 pcs, 2 sets of 2 kurtis = 4 pcs.
        A set kit itself is 1 outfit times its highest garment quantity.
        """
        self.ensure_one()
        if self.kind == 'set':
            return max(self.line_ids.mapped('quantity') or [1.0]) or 1.0
        return sum(line.quantity * self._cc_textile_line_pieces(line) for line in self.line_ids)

    def _cc_textile_sold_set_rows(self, sold_qty, net_amount):
        """One printable row per member set for a bundle actually sold.

        Given the bundle was sold ``sold_qty`` times for a net ``net_amount``
        (excl. tax), return a row per member set with the set's own sale price
        as ``rate`` and the bundle's net amount distributed across the sets in
        proportion to their list value. ``amount = disc_rate * quantity`` and
        the set amounts sum back to ``net_amount`` exactly (the last row absorbs
        any rounding residual), so no separate discount line is needed on the
        printed invoice / order form.

        Each row: ``{product, name, quantity, rate, disc_rate, amount, uom}``.
        The ``product`` record is carried so a report can read further fields
        (e.g. ``l10n_in_hsn_code``) without this module depending on l10n_in.
        """
        self.ensure_one()
        weighted = []
        total_list = 0.0
        for line in self.line_ids.sorted('sequence'):
            product = line.product_id
            qty = line.quantity * sold_qty
            rate = product.lst_price
            list_total = rate * qty
            total_list += list_total
            weighted.append((product, qty, rate, list_total))
        factor = (net_amount / total_list) if total_list else 0.0
        rows = []
        running = 0.0
        last = len(weighted) - 1
        for index, (product, qty, rate, list_total) in enumerate(weighted):
            # Snap the final row so the set amounts sum to net_amount exactly.
            amount = (net_amount - running) if index == last else list_total * factor
            running += amount
            rows.append({
                'product': product,
                'name': product.with_context(display_default_code=False).display_name,
                'quantity': qty,
                'rate': rate,
                'disc_rate': (amount / qty) if qty else 0.0,
                'amount': amount,
                'uom': product.uom_id.name or '',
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

    def _cc_textile_kit_attribute_values(self):
        """Map attribute -> attribute value for this kit as a whole.

        A member set is a single-variant kit product, so it carries no
        attributes of its own -- its colour and size live on the garments
        inside it. An attribute describes the kit only when every component
        that carries it agrees on one value: the set "M RUST" is Size=M (kurti
        + bottom) and Colour=RUST (all three garments), while a mixed-size kit
        legitimately drops Size.
        """
        self.ensure_one()
        values_per_attribute = {}
        for line in self.line_ids:
            for ptav in line.product_id.product_template_attribute_value_ids:
                values_per_attribute.setdefault(ptav.attribute_id, set()).add(
                    ptav.product_attribute_value_id
                )
        return {
            attribute: next(iter(values))
            for attribute, values in values_per_attribute.items()
            if len(values) == 1
        }

    @api.model
    def _cc_textile_line_attribute_values(self, line):
        """Map attribute -> attribute value for a bundle line component.

        Regular variants expose their attributes directly; set option kit
        products are single-variant templates, so their color/size comes from
        the generating set option's ``option_key``. Sets built by the bundle
        composer are kits in their own right and carry neither, so their
        colour/size is read off the garments they contain.
        """
        values_by_attribute = {
            ptav.attribute_id: ptav.product_attribute_value_id
            for ptav in line.product_id.product_template_attribute_value_ids
        }
        if values_by_attribute:
            return values_by_attribute

        template = line.product_id.product_tmpl_id
        option = template.cc_textile_set_option_id
        if option:
            try:
                option_key = json.loads(option.option_key or '{}')
            except ValueError:
                return {}
            value_ids = [int(value_id) for value_id in option_key.values() if value_id]
            values = self.env['product.attribute.value'].browse(value_ids).exists()
            return {value.attribute_id: value for value in values}

        if template.cc_textile_bundle_id:
            return template.cc_textile_bundle_id._cc_textile_kit_attribute_values()
        return {}

    @api.model
    def _cc_textile_attribute_value_swatch(self, value):
        """CSS colour for a colour attribute value's website swatch, or ``''``."""
        if not value:
            return ''
        if value.html_color:
            return value.html_color
        return COLOUR_SWATCHES.get((value.name or '').strip().lower(), '')

    def _cc_textile_get_website_matrix_data(self):
        """Return a "colour by size" matrix for the website bundle summary.

        Sizes run across the columns and colours down the rows, because a bundle
        is usually one colour in several sizes -- which reads as a single row of
        size columns. So the colour attribute is the row axis and the non-colour
        attribute that actually differentiates the components (e.g. Size) is the
        column axis. A colour that is constant across the bundle still earns its
        row, since it labels the whole matrix; every other constant attribute
        (e.g. a single Brand) carries no matrix information and never becomes an
        axis, so it can't hide the size breakdown. Lines without both axis values
        are listed separately in ``extras``. Returns an empty dict when the
        bundle components carry no variant attributes at all.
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

        def is_colour(attribute):
            # ``display_type`` is the reliable marker, but textile databases
            # routinely leave colour attributes as plain radio buttons, so fall
            # back to the attribute name.
            return (
                attribute.display_type == 'color'
                or bool(COLOUR_ATTRIBUTE_RE.search(attribute.name or ''))
            )

        varying = [a for a in lines_per_attribute if distinct_count(a) > 1]
        if not varying:
            # Every component shares the same colour and size (a set is one
            # colour in one size by definition). There is nothing to tabulate,
            # so the caller falls back to the plain component list.
            return {}

        colour_attribute = most_informative([a for a in lines_per_attribute if is_colour(a)])
        if colour_attribute is not None:
            # Colour down the rows, the most-varying non-colour attribute
            # (e.g. Size) across the columns. Other constant attributes are
            # skipped so they can't take the column axis from Size.
            row_attribute = colour_attribute
            col_attribute = most_informative([a for a in varying if a != colour_attribute])
            if col_attribute is None:
                # Only the colour tells the components apart: it takes the
                # columns and there is nothing left to label the rows with.
                col_attribute, row_attribute = colour_attribute, None
        else:
            # No colour attribute: fall back to the two attributes that best
            # differentiate the components, the most varied one as the columns.
            ranked = sorted(
                varying,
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
            cell_qty[key] = cell_qty.get(key, 0.0) + line.quantity * self._cc_textile_line_pieces(line)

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

        cols_are_colours = is_colour(col_attribute)
        rows_are_colours = bool(row_attribute) and is_colour(row_attribute)

        def swatch(value, is_colour_axis):
            return self._cc_textile_attribute_value_swatch(value) if is_colour_axis else ''

        total_qty = self._cc_textile_piece_count() if self.kind == 'bundle' else self._cc_textile_set_count()
        return {
            'col_attribute': col_attribute.name,
            'row_attribute': row_attribute.name if row_attribute else '',
            'columns': [
                {'name': value.name, 'swatch': swatch(value, cols_are_colours)}
                for value in columns
            ],
            'rows': [
                {
                    'name': row_value.name if row_value else '',
                    'swatch': swatch(row_value, rows_are_colours),
                    'cells': [cell(row_value, col_value) for col_value in columns],
                }
                for row_value in rows
            ],
            'extras': [
                {
                    'name': line.product_id.display_name,
                    'qty': line.quantity * self._cc_textile_line_pieces(line),
                    'label': self._cc_textile_format_matrix_qty(
                        line.quantity * self._cc_textile_line_pieces(line)
                    ),
                }
                for line in extra_lines
            ],
            'total': {
                'qty': total_qty,
                'label': self._cc_textile_format_matrix_qty(total_qty),
            },
        }

    def action_open_stock_quants(self):
        """Odoo's On Hand screen for this kit's garments (count/adjust there)."""
        self.ensure_one()
        variant_ids = list(self._cc_textile_pieces_per_kit())
        if not variant_ids:
            raise UserError(_("%s has no garments yet.", self.display_name))
        action = self.env['product.product'].browse(variant_ids).action_open_quants()
        action['name'] = _('On Hand: %s', self.display_name)
        action.setdefault('context', {}).pop('default_product_tmpl_id', None)
        return action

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

    def action_open_in_composer(self):
        """Reopen this bundle in the one-page builder to edit it in place."""
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'cc_textile_bundle_composer',
            'name': _('Edit %s', self.name),
            'context': {'cc_bc_bundle_id': self.id},
        }

    def action_duplicate_in_composer(self):
        """Open the builder prefilled from this bundle, to save as a new one."""
        self.ensure_one()
        if self.kind != 'bundle' or not self.product_tmpl_id:
            raise UserError(_("Only built bundles can be duplicated in the builder."))
        return {
            'type': 'ir.actions.client',
            'tag': 'cc_textile_bundle_composer',
            'name': _('Duplicate %s', self.name),
            'context': {'cc_bc_copy_from': self.id},
        }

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

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._cc_textile_kits_to_resize()._cc_textile_after_kit_change()
        return lines

    def write(self, vals):
        result = super().write(vals)
        if {'quantity', 'product_id', 'sequence'} & set(vals):
            self._sync_bom_line_quantity()
        if 'product_id' in vals:
            self._cc_textile_kits_to_resize()._cc_textile_after_kit_change()
        return result

    def unlink(self):
        kits = self._cc_textile_kits_to_resize()
        # Keep the phantom BoM in step: a removed bundle/set line must also
        # drop its kit component, or the kit would keep exploding into it.
        # The BoM mirror is internal bookkeeping, so it runs as sudo -- the
        # acting user may not have MRP rights.
        for line in self.sudo():
            bom_line = line._get_matching_bom_line()
            if bom_line:
                bom_line.unlink()
        result = super().unlink()
        kits.exists()._cc_textile_after_kit_change()
        return result

    def _cc_textile_kits_to_resize(self):
        """Kits whose ``size_names`` these lines feed: their own kit and, for
        a set, every bundle that contains it."""
        if self.env.context.get('cc_textile_skip_size_refresh'):
            return self.env['cc.textile.bundle']
        kits = self.sudo().bundle_id
        sets = kits.filtered(lambda kit: kit.kind == 'set' and kit.product_id)
        if sets:
            kits |= self.sudo().search([('product_id', 'in', sets.product_id.ids)]).bundle_id
        return kits

    def _sync_bom_line_quantity(self):
        for line in self.sudo():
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
