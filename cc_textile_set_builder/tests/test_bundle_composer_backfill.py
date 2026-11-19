from odoo.fields import Command
from odoo.tests import tagged, TransactionCase

from ..models.cc_textile_bundle_backfill import BACKFILL_CRON_XMLID, CURSOR_PARAM


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleBackfill(TransactionCase):
    """One-shot backfill of website categories on pre-existing kits."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Bundle = cls.env['cc.textile.bundle']
        cls.PublicCategory = cls.env['product.public.category']
        cls.bundle_root = cls.env.ref(
            'cc_textile_set_builder.cc_textile_bundle_public_category')
        cls.set_root = cls.env.ref(
            'cc_textile_set_builder.cc_textile_set_public_category')
        cls.cron = cls.env.ref(BACKFILL_CRON_XMLID)

        BundleTemplate = cls.env['cc.textile.bundle.template']
        BundleTemplate._cc_textile_seed_default_templates()
        cls.three_piece = BundleTemplate.search(
            [('name', '=', 'Standard 3 Piece')], limit=1)
        cls.two_piece = BundleTemplate.search([('name', '=', '2 Piece Set')], limit=1)
        # Templates users made in the database (e.g. "Pair", "3 Piece") can
        # share roles with the seeded ones and make inference ambiguous;
        # set them aside so the tests only see the seeded templates.
        (BundleTemplate.search([]) - cls.three_piece - cls.two_piece).active = False
        composer = cls.env['cc.textile.bundle.composer']
        cls.roles = {
            role: composer._cc_textile_role_category(role)
            for role in ('Kurti', 'Bottom', 'Dupatta')
        }

    def setUp(self):
        super().setUp()
        # Every test starts from a rewound cursor so it sees its own records.
        self.Bundle._cc_textile_backfill_restart()

    # ── helpers: build the "legacy" shape the backfill has to repair ───

    def _piece(self, name, role):
        return self.env['product.template'].create({
            'name': name,
            'type': 'consu',
            'is_storable': True,
            'categ_id': self.roles[role].id,
        }).product_variant_id

    def _legacy_set(self, name, roles):
        """A set kit as the builder used to make them: no template, no categories."""
        kit = self.Bundle._cc_textile_create_kit(
            name=name,
            price=500,
            lines=[
                {'product_id': self._piece('%s %s' % (name, role), role).id,
                 'quantity': 1, 'sequence': 10 * index}
                for index, role in enumerate(roles, start=1)
            ],
            kind='set', publish=False, assign_barcode=False,
        )
        kit.cc_textile_template_id = False
        kit.product_tmpl_id.public_categ_ids = [Command.clear()]
        return kit

    def _legacy_bundle(self, name, set_kits):
        kit = self.Bundle._cc_textile_create_kit(
            name=name,
            price=1500,
            lines=[
                {'product_id': set_kit.product_id.id, 'quantity': 1,
                 'sequence': 10 * index}
                for index, set_kit in enumerate(set_kits, start=1)
            ],
            kind='bundle', publish=False,
            public_categs=self.bundle_root, assign_barcode=False,
        )
        kit.cc_textile_template_id = False
        return kit

    def _run_to_completion(self):
        """A single call must finish the whole job -- that is the contract."""
        self.Bundle._cc_textile_cron_backfill_website_categories()
        self.assertEqual(
            self.Bundle._cc_textile_cron_backfill_website_categories(), 0,
            'one run must leave nothing behind',
        )

    def _child(self, root, name):
        return self.PublicCategory.search([
            ('name', '=', name), ('parent_id', '=', root.id),
        ])

    # ── tests ──────────────────────────────────────────────────────────

    def test_backfill_infers_template_from_component_roles(self):
        set_kit = self._legacy_set('BF Legacy Set', ['Kurti', 'Bottom', 'Dupatta'])
        bundle = self._legacy_bundle('BF Legacy Bundle', set_kit)
        self.assertFalse(set_kit.product_tmpl_id.public_categ_ids)

        self._run_to_completion()

        self.assertEqual(set_kit.cc_textile_template_id, self.three_piece,
                         'roles Kurti+Bottom+Dupatta identify Standard 3 Piece')
        self.assertEqual(
            set_kit.product_tmpl_id.public_categ_ids,
            self.set_root | self._child(self.set_root, 'Standard 3 Piece'),
        )
        self.assertEqual(
            bundle.product_tmpl_id.public_categ_ids,
            self.bundle_root | self._child(self.bundle_root, 'Standard 3 Piece'),
        )
        self.assertEqual(bundle.cc_textile_template_id, self.three_piece)

    def test_backfill_tags_pieces_with_their_role(self):
        self._legacy_set('BF Pieces', ['Kurti', 'Bottom'])
        self._run_to_completion()
        for role in ('Kurti', 'Bottom'):
            piece = self.env['product.template'].search(
                [('name', '=', 'BF Pieces %s' % role)], limit=1)
            role_category = self.PublicCategory.search(
                [('name', '=', role), ('parent_id', '=', False)])
            self.assertEqual(len(role_category), 1)
            self.assertIn(role_category, piece.public_categ_ids)

    def test_backfill_never_publishes(self):
        set_kit = self._legacy_set('BF Quiet', ['Kurti', 'Bottom'])
        bundle = self._legacy_bundle('BF Quiet Bundle', set_kit)
        self._run_to_completion()
        self.assertFalse(bundle.product_tmpl_id.is_published)
        self.assertFalse(set_kit.product_tmpl_id.is_published)
        self.assertFalse(
            self.env['product.template'].search(
                [('name', '=', 'BF Quiet Kurti')], limit=1).is_published)

    def test_unmatched_roles_get_the_root_only(self):
        odd = self.env['product.category'].create({'name': 'BF Odd Role'})
        piece = self.env['product.template'].create({
            'name': 'BF Odd Piece', 'type': 'consu', 'categ_id': odd.id,
        }).product_variant_id
        set_kit = self.Bundle._cc_textile_create_kit(
            name='BF Odd Set', price=100,
            lines=[{'product_id': piece.id, 'quantity': 1, 'sequence': 10}],
            kind='set', publish=False, assign_barcode=False)
        set_kit.cc_textile_template_id = False
        set_kit.product_tmpl_id.public_categ_ids = [Command.clear()]

        self._run_to_completion()

        self.assertFalse(set_kit.cc_textile_template_id)
        self.assertEqual(set_kit.product_tmpl_id.public_categ_ids, self.set_root,
                         'an unguessable set still gets the Sets root')

    def test_manual_categories_survive(self):
        manual = self.PublicCategory.create({'name': 'BF Manual Tag'})
        set_kit = self._legacy_set('BF Keep', ['Kurti', 'Bottom'])
        set_kit.product_tmpl_id.public_categ_ids = [Command.set(manual.ids)]
        self._run_to_completion()
        self.assertIn(manual, set_kit.product_tmpl_id.public_categ_ids)
        self.assertIn(self.set_root, set_kit.product_tmpl_id.public_categ_ids)

    def test_hand_made_children_of_the_roots_survive(self):
        """"Bundles / 3 Pcs" is the shop owner's, not ours -- never strip it."""
        hand_made = self.PublicCategory.create({
            'name': 'BF Hand Made Child', 'parent_id': self.bundle_root.id,
        })
        set_kit = self._legacy_set('BF Curated', ['Kurti', 'Bottom', 'Dupatta'])
        bundle = self._legacy_bundle('BF Curated Bundle', set_kit)
        bundle.product_tmpl_id.public_categ_ids = [Command.link(hand_made.id)]

        self._run_to_completion()

        self.assertIn(hand_made, bundle.product_tmpl_id.public_categ_ids,
                      'a curated child of Bundles must not be treated as ours')
        self.assertIn(self._child(self.bundle_root, 'Standard 3 Piece'),
                      bundle.product_tmpl_id.public_categ_ids)

    def test_catch_all_categories_are_never_walked(self):
        """A role pointing at "Goods" must not tag the whole catalogue."""
        goods = self.env.ref('product.product_category_goods')
        stray = self.env['product.template'].create({
            'name': 'BF Unrelated Stock', 'type': 'consu', 'categ_id': goods.id,
        })
        self.env['cc.textile.bundle.template'].create({
            'name': 'BF Sloppy Template',
            'line_ids': [Command.create({
                'role_categ_id': goods.id, 'default_qty': 1,
            })],
        })

        self._run_to_completion()

        self.assertFalse(stray.public_categ_ids,
                         'products in a catch-all category must be left alone')

    def test_backfill_creates_no_product_attributes(self):
        Attribute = self.env['product.attribute']
        before = Attribute.search_count([])
        self._legacy_set('BF No Attrs', ['Kurti', 'Bottom'])
        self._run_to_completion()
        self.assertEqual(Attribute.search_count([]), before,
                         'a category backfill must not create Colour/Size')

    def test_cron_disables_itself_and_is_idempotent(self):
        self._legacy_set('BF Stop', ['Kurti', 'Bottom'])
        self.assertTrue(self.cron.active)
        self._run_to_completion()
        self.assertFalse(self.cron.active, 'the cron must switch itself off')

        # A further run is a no-op: cursors have moved past everything.
        self.assertEqual(
            self.Bundle._cc_textile_cron_backfill_website_categories(), 0)

    def test_finishing_inside_a_cron_run_does_not_raise(self):
        """The job must not write to its own cron row while it is running.

        Odoo locks the ir.cron record for the duration of the run, so
        ``active = False`` from inside raises and rolls back the whole
        transaction -- taking every category update with it. The progress
        record's ``deactivate`` flag is the supported way to ask for it.
        """
        set_kit = self._legacy_set('BF Cron Ctx', ['Kurti', 'Bottom'])
        # The Kurti+Bottom template is "2 Piece Set" out of the box, but a
        # database may rename it or hold a second one with the same roles
        # (e.g. "Pair"). Expect whatever the backfill itself infers: that
        # template's child category, or the bare Sets root when ambiguous.
        template = set_kit._cc_textile_infer_bundle_template()
        progress = self.env['ir.cron.progress'].create({
            'cron_id': self.cron.id, 'done': 0, 'remaining': 0,
        })
        bundle = self.Bundle.with_context(
            ir_cron_progress_id=progress.id, cron_id=self.cron.id,
        )

        bundle._cc_textile_cron_backfill_website_categories()

        self.assertTrue(
            progress.deactivate,
            'the job must flag deactivation instead of writing to the cron',
        )
        expected = (self._child(self.set_root, template.name)
                    if template else self.set_root)
        self.assertTrue(expected)
        self.assertIn(expected,
                      set_kit.product_tmpl_id.public_categ_ids,
                      'the work must survive, not be rolled back')

    def test_one_run_covers_every_phase(self):
        """The whole chain must land in a single click of Run Manually."""
        set_kit = self._legacy_set('BF OneShot', ['Kurti', 'Bottom', 'Dupatta'])
        bundle = self._legacy_bundle('BF OneShot Bundle', set_kit)
        piece = self.env['product.template'].search(
            [('name', '=', 'BF OneShot Kurti')], limit=1)

        self.Bundle._cc_textile_cron_backfill_website_categories()

        self.assertIn(self._child(self.set_root, 'Standard 3 Piece'),
                      set_kit.product_tmpl_id.public_categ_ids)
        self.assertIn(self._child(self.bundle_root, 'Standard 3 Piece'),
                      bundle.product_tmpl_id.public_categ_ids)
        self.assertTrue(piece.public_categ_ids,
                        'pieces must be tagged in the same run, not the next one')

    def test_batch_cap_stops_a_run_without_losing_progress(self):
        self._legacy_set('BF Capped', ['Kurti', 'Bottom'])
        # One batch only: the sets phase runs, the rest waits for the next run.
        self.Bundle._cc_textile_cron_backfill_website_categories(max_batches=1)
        self.assertTrue(self.cron.active, 'a capped run must not declare victory')
        self._run_to_completion()
        self.assertFalse(self.cron.active)

    def test_restart_can_target_a_single_phase(self):
        param = self.env['ir.config_parameter'].sudo()
        for phase, _runner in self.Bundle._cc_textile_backfill_phases():
            param.set_param(CURSOR_PARAM % phase, '7')
        self.cron.active = False

        self.Bundle._cc_textile_backfill_restart(phases=['bundle'])

        self.assertEqual(param.get_param(CURSOR_PARAM % 'bundle'), '0')
        self.assertEqual(param.get_param(CURSOR_PARAM % 'set'), '7',
                         'phases not named must keep their cursors')
        self.assertTrue(self.cron.active,
                        'a partial restart still re-arms the cron')

    def test_cursor_advances_so_work_is_not_repeated(self):
        self._legacy_set('BF Cursor', ['Kurti', 'Bottom'])
        param = self.env['ir.config_parameter'].sudo()
        self.assertEqual(int(param.get_param(CURSOR_PARAM % 'set', 0) or 0), 0)
        self.Bundle._cc_textile_cron_backfill_website_categories()
        self.assertGreater(int(param.get_param(CURSOR_PARAM % 'set', 0) or 0), 0)

    def test_already_correct_records_are_left_alone(self):
        composer = self.env['cc.textile.bundle.composer']
        colour = self.env['product.attribute'].create({
            'name': 'BF Colour', 'create_variant': 'always',
            'value_ids': [Command.create({'name': 'BF Red'})],
        })
        size = self.env['product.attribute'].create({
            'name': 'BF Size', 'create_variant': 'always',
            'value_ids': [Command.create({'name': 'BF M'})],
        })
        action = composer.composer_create({
            'bundle_name': 'BF Fresh', 'bundle_price': 900,
            'public_categ_ids': self.bundle_root.ids,
            'sets': [{
                'mode': 'new', 'set_name': 'BF Fresh Set', 'set_price': 900,
                'quantity': 1, 'template_id': self.two_piece.id,
                'components': [{
                    'role_name': role, 'garment_name': 'BF Fresh %s' % role,
                    'colour_value_id': colour.value_ids[0].id,
                    'size_value_id': size.value_ids[0].id,
                    'price': 200, 'cost_price': 100, 'quantity': 1,
                    'on_hand_qty': 1,
                } for role in ('Kurti', 'Bottom')],
            }],
        })
        bundle = self.env['product.template'].browse(
            action['res_id']).cc_textile_bundle_id
        before = bundle.product_tmpl_id.public_categ_ids

        self._run_to_completion()

        self.assertEqual(bundle.product_tmpl_id.public_categ_ids, before)
        self.assertEqual(bundle.cc_textile_template_id, self.two_piece)
