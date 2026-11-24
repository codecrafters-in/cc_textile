from odoo.fields import Command
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleComposerCategories(TransactionCase):
    """Website categories derived from the bundle template and garment roles.

    Bundle kit -> ``Bundles`` + ``Bundles / <template>``
    Set kit    -> ``Sets`` + ``Sets / <template>``
    Garment    -> ``<role>`` at the top level
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.composer = cls.env['cc.textile.bundle.composer']
        cls.PublicCategory = cls.env['product.public.category']
        cls.bundle_root = cls.env.ref(
            'cc_textile_set_builder.cc_textile_bundle_public_category')
        cls.set_root = cls.env.ref(
            'cc_textile_set_builder.cc_textile_set_public_category')
        cls.colour = cls.env['product.attribute'].create({
            'name': 'PC Colour',
            'display_type': 'color',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'PC Red'})],
        })
        cls.size = cls.env['product.attribute'].create({
            'name': 'Size',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'PC M'})],
        })
        cls.red = cls.colour.value_ids[:1]
        cls.m = cls.size.value_ids[:1]

        BundleTemplate = cls.env['cc.textile.bundle.template']
        BundleTemplate._cc_textile_seed_default_templates()
        cls.three_piece = BundleTemplate.search(
            [('name', '=', 'Standard 3 Piece')], limit=1)
        cls.two_piece = BundleTemplate.search([('name', '=', '2 Piece Set')], limit=1)

    # ── helpers ────────────────────────────────────────────────────────

    def _component(self, name, role):
        return {
            'role_name': role,
            'garment_name': name,
            'colour_value_id': self.red.id,
            'size_value_id': self.m.id,
            'price': 200,
            'cost_price': 100,
            'quantity': 1,
            'on_hand_qty': 5,
        }

    def _set_row(self, name, template, roles):
        return {
            'mode': 'new',
            'set_name': name,
            'set_price': 600,
            'quantity': 1,
            'template_id': template.id,
            'components': [
                self._component('%s %s' % (name, role), role) for role in roles
            ],
        }

    def _create(self, bundle_name, set_rows, public_categ_ids=None, publish=False):
        action = self.composer.composer_create({
            'bundle_name': bundle_name,
            'bundle_price': 1200,
            'publish': publish,
            'public_categ_ids': (
                self.bundle_root.ids if public_categ_ids is None else public_categ_ids
            ),
            'sets': set_rows,
        })
        return self.env['product.template'].browse(action['res_id']).cc_textile_bundle_id

    def _child(self, root, name):
        return self.PublicCategory.search([
            ('name', '=', name), ('parent_id', '=', root.id),
        ])

    def _garment(self, name):
        return self.env['product.template'].search([('name', '=', name)], limit=1)

    # ── create ─────────────────────────────────────────────────────────

    def test_create_assigns_root_and_template_categories(self):
        bundle = self._create('PC Bundle', [
            self._set_row('PC Bundle Set', self.three_piece,
                          ['Kurti', 'Bottom', 'Dupatta']),
        ])

        bundle_child = self._child(self.bundle_root, 'Standard 3 Piece')
        set_child = self._child(self.set_root, 'Standard 3 Piece')
        self.assertEqual(len(bundle_child), 1)
        self.assertEqual(len(set_child), 1)
        self.assertNotEqual(
            bundle_child, set_child,
            'the template child under Bundles and under Sets are two records',
        )

        self.assertEqual(
            bundle.product_tmpl_id.public_categ_ids,
            self.bundle_root | bundle_child,
        )
        set_kit = bundle.member_set_ids
        self.assertEqual(len(set_kit), 1)
        self.assertEqual(
            set_kit.product_tmpl_id.public_categ_ids, self.set_root | set_child)
        self.assertEqual(set_kit.cc_textile_template_id, self.three_piece)
        self.assertEqual(bundle.cc_textile_template_id, self.three_piece)

    def test_create_assigns_role_categories_to_garments(self):
        self._create('PC Roles', [
            self._set_row('PC Roles Set', self.three_piece,
                          ['Kurti', 'Bottom', 'Dupatta']),
        ])
        for role in ('Kurti', 'Bottom', 'Dupatta'):
            garment = self._garment('PC Roles Set %s' % role)
            self.assertTrue(garment, 'garment %s must exist' % role)
            role_category = self._child(self.PublicCategory.browse(), role)
            self.assertEqual(len(role_category), 1)
            self.assertIn(
                role_category, garment.public_categ_ids,
                'garment must carry its top-level role category',
            )
            self.assertFalse(
                role_category.parent_id, 'role categories stay at the top level')

    def test_categorised_products_are_not_auto_published(self):
        """A website category must not publish anything by itself.

        ``product_barcodelookup`` publishes any product created with a
        ``public_categ_ids`` value unless ``is_published`` is in the create
        vals, so every level has to state it explicitly.
        """
        bundle = self._create('PC Unpublished', [
            self._set_row('PC Unpublished Set', self.three_piece, ['Kurti', 'Bottom']),
        ])
        self.assertFalse(bundle.product_tmpl_id.is_published,
                         'the bundle must honour the Publish checkbox')
        self.assertFalse(bundle.member_set_ids.product_tmpl_id.is_published,
                         'set kits are never published')
        self.assertFalse(self._garment('PC Unpublished Set Kurti').is_published,
                         'garment pieces are categorised but not published')

    def test_publish_flag_still_publishes_the_bundle(self):
        bundle = self._create('PC Published', [
            self._set_row('PC Published Set', self.three_piece, ['Kurti']),
        ], publish=True)
        self.assertTrue(bundle.product_tmpl_id.is_published)
        self.assertFalse(bundle.member_set_ids.product_tmpl_id.is_published)

    def test_mixed_templates_give_one_child_each(self):
        bundle = self._create('PC Mixed', [
            self._set_row('PC Mixed A', self.three_piece,
                          ['Kurti', 'Bottom', 'Dupatta']),
            self._set_row('PC Mixed B', self.two_piece, ['Kurti', 'Bottom']),
        ])
        self.assertEqual(
            bundle.product_tmpl_id.public_categ_ids,
            self.bundle_root
            | self._child(self.bundle_root, 'Standard 3 Piece')
            | self._child(self.bundle_root, '2 Piece Set'),
        )
        self.assertFalse(
            bundle.cc_textile_template_id,
            'a bundle mixing templates is not "built from" any single one',
        )
        by_name = {kit.name: kit for kit in bundle.member_set_ids}
        self.assertEqual(
            by_name['PC Mixed A'].product_tmpl_id.public_categ_ids,
            self.set_root | self._child(self.set_root, 'Standard 3 Piece'),
        )
        self.assertEqual(
            by_name['PC Mixed B'].product_tmpl_id.public_categ_ids,
            self.set_root | self._child(self.set_root, '2 Piece Set'),
        )

    def test_categories_are_reused_not_duplicated(self):
        self._create('PC Once', [
            self._set_row('PC Once Set', self.three_piece, ['Kurti', 'Bottom']),
        ])
        counts = {
            'bundle_child': len(self._child(self.bundle_root, 'Standard 3 Piece')),
            'set_child': len(self._child(self.set_root, 'Standard 3 Piece')),
            'kurti': self.PublicCategory.search_count(
                [('name', '=', 'Kurti'), ('parent_id', '=', False)]),
        }
        self._create('PC Twice', [
            self._set_row('PC Twice Set', self.three_piece, ['Kurti', 'Bottom']),
        ])
        self.assertEqual(len(self._child(self.bundle_root, 'Standard 3 Piece')),
                         counts['bundle_child'])
        self.assertEqual(len(self._child(self.set_root, 'Standard 3 Piece')),
                         counts['set_child'])
        self.assertEqual(
            self.PublicCategory.search_count(
                [('name', '=', 'Kurti'), ('parent_id', '=', False)]),
            counts['kurti'],
        )

    def test_new_template_creates_its_categories(self):
        BundleTemplate = self.env['cc.textile.bundle.template']
        fresh = BundleTemplate.create({
            'name': 'PC Festive 4 Piece',
            'line_ids': [Command.create({
                'role_categ_id': self.composer._cc_textile_role_category('Kurti').id,
                'default_qty': 1,
            })],
        })
        self.assertFalse(self._child(self.bundle_root, 'PC Festive 4 Piece'))
        self._create('PC Festive', [
            self._set_row('PC Festive Set', fresh, ['Kurti']),
        ])
        self.assertEqual(len(self._child(self.bundle_root, 'PC Festive 4 Piece')), 1)
        self.assertEqual(len(self._child(self.set_root, 'PC Festive 4 Piece')), 1)

    def test_existing_garment_gains_role_category_without_losing_others(self):
        manual = self.PublicCategory.create({'name': 'PC Manual Garment Tag'})
        garment = self.env['product.template'].create({
            'name': 'PC Preexisting Kurti',
            'type': 'consu',
            'is_storable': True,
            'public_categ_ids': [Command.set(manual.ids)],
        })
        self._create('PC Reuse', [{
            'mode': 'new',
            'set_name': 'PC Reuse Set',
            'set_price': 600,
            'quantity': 1,
            'template_id': self.three_piece.id,
            'components': [dict(
                self._component('PC Preexisting Kurti', 'Kurti'),
                garment_tmpl_id=garment.id,
            )],
        }])
        role_category = self._child(self.PublicCategory.browse(), 'Kurti')
        self.assertIn(role_category, garment.public_categ_ids)
        self.assertIn(manual, garment.public_categ_ids)

    # ── edit ───────────────────────────────────────────────────────────

    def test_edit_state_returns_set_template(self):
        bundle = self._create('PC Edit State', [
            self._set_row('PC Edit State Set', self.three_piece, ['Kurti', 'Bottom']),
        ])
        state = self.composer.composer_load({'bundle_id': bundle.id})['edit']
        self.assertEqual(state['sets'][0]['template_id'], self.three_piece.id)

    def test_edit_switching_template_refreshes_categories(self):
        bundle = self._create('PC Switch', [
            self._set_row('PC Switch Set', self.three_piece,
                          ['Kurti', 'Bottom', 'Dupatta']),
        ])
        template = bundle.product_tmpl_id
        manual = self.PublicCategory.create({'name': 'PC Manual Bundle Tag'})
        template.public_categ_ids = [Command.link(manual.id)]

        state = self.composer.composer_load({'bundle_id': bundle.id})['edit']
        set_row = state['sets'][0]
        self.composer.composer_update(bundle.id, {
            'bundle_name': state['bundle_name'],
            'bundle_price': state['bundle_price'],
            'public_categ_ids': state['public_categ_ids'],
            'sets': [{
                'mode': 'edit',
                'set_bundle_id': set_row['set_bundle_id'],
                'template_id': self.two_piece.id,
                'set_name': set_row['set_name'],
                'set_price': set_row['set_price'],
                'quantity': set_row['quantity'],
                'components': [
                    {
                        'variant_id': component['variant_id'],
                        'role_name': component['role_name'],
                        'garment_name': component['garment_name'],
                        'price': component['price'],
                        'quantity': component['quantity'],
                    }
                    for component in set_row['components']
                    if component['role_name'] != 'Dupatta'
                ],
            }],
        })

        old_child = self._child(self.bundle_root, 'Standard 3 Piece')
        new_child = self._child(self.bundle_root, '2 Piece Set')
        self.assertNotIn(old_child, template.public_categ_ids,
                         'the superseded template category must be dropped')
        self.assertIn(new_child, template.public_categ_ids)
        self.assertIn(self.bundle_root, template.public_categ_ids)
        self.assertIn(manual, template.public_categ_ids,
                      'a hand-added category must survive the update')

        set_kit = bundle.member_set_ids
        self.assertEqual(set_kit.cc_textile_template_id, self.two_piece)
        self.assertEqual(
            set_kit.product_tmpl_id.public_categ_ids,
            self.set_root | self._child(self.set_root, '2 Piece Set'),
        )

    def test_edit_without_changes_keeps_categories_stable(self):
        bundle = self._create('PC Stable', [
            self._set_row('PC Stable Set', self.three_piece, ['Kurti', 'Bottom']),
        ])
        template = bundle.product_tmpl_id
        before = template.public_categ_ids

        state = self.composer.composer_load({'bundle_id': bundle.id})['edit']
        set_row = state['sets'][0]
        self.composer.composer_update(bundle.id, {
            'bundle_name': state['bundle_name'],
            'bundle_price': state['bundle_price'],
            'public_categ_ids': state['public_categ_ids'],
            'sets': [{
                'mode': 'edit',
                'set_bundle_id': set_row['set_bundle_id'],
                'template_id': set_row['template_id'],
                'set_name': set_row['set_name'],
                'set_price': set_row['set_price'],
                'quantity': set_row['quantity'],
                'components': [
                    {
                        'variant_id': component['variant_id'],
                        'role_name': component['role_name'],
                        'garment_name': component['garment_name'],
                        'price': component['price'],
                        'quantity': component['quantity'],
                    }
                    for component in set_row['components']
                ],
            }],
        })
        self.assertEqual(template.public_categ_ids, before)
