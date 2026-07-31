from psycopg2 import IntegrityError

from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.website_sale.tests.common import MockRequest, WebsiteSaleCommon

from odoo.addons.cc_textile_set_builder.models.cc_textile_bundle import COLOUR_SWATCHES


@tagged('post_install', '-at_install', 'cc_textile_design_family')
class TestTextileDesignFamily(WebsiteSaleCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.colour_attribute = cls.env['product.attribute'].create({
            'name': 'Family Color',
            'sequence': 1,
            'value_ids': [
                Command.create({'name': 'Pink', 'sequence': 1}),
                Command.create({'name': 'Rust', 'sequence': 2}),
                Command.create({'name': 'Firozi', 'sequence': 3}),
            ],
        })
        cls.size_attribute = cls.env['product.attribute'].create({
            'name': 'Family Size',
            'sequence': 2,
            'value_ids': [
                Command.create({'name': 'M', 'sequence': 1}),
                Command.create({'name': 'XL', 'sequence': 2}),
            ],
        })
        cls.garment = cls.env['product.template'].create({
            'name': 'Family Kurti',
            'attribute_line_ids': [
                Command.create({
                    'attribute_id': cls.colour_attribute.id,
                    'value_ids': [Command.set(cls.colour_attribute.value_ids.ids)],
                }),
                Command.create({
                    'attribute_id': cls.size_attribute.id,
                    'value_ids': [Command.set(cls.size_attribute.value_ids.ids)],
                }),
            ],
        })

        cls.pink = cls._create_kit('Design 4102 Pink', 'Pink', 'M')
        cls.rust = cls._create_kit('Design 4103 Rust', 'Rust', 'M')
        cls.firozi = cls._create_kit('Design 4104 Firozi', 'Firozi', 'M')
        cls.kits = cls.pink | cls.rust | cls.firozi

    @classmethod
    def _create_kit(cls, name, colour_name, size_name):
        """A published bundle product: single variant, no attribute lines.

        This is the shape the feature exists for -- its colour lives on the
        garments inside it, not on the template.
        """
        bundle = cls.env['cc.textile.bundle'].create({
            'name': name,
            'code': 'TEST-DF-%s' % name.replace(' ', '-'),
            'line_ids': [
                Command.create({
                    'product_id': cls.garment.product_variant_ids.filtered(
                        lambda variant: {colour_name, size_name} <= set(
                            variant.product_template_attribute_value_ids.mapped('name')
                        )
                    )[:1].id,
                    'quantity': 1.0,
                }),
            ],
        })
        template = cls.env['product.template'].create({
            'name': name,
            'sale_ok': True,
            'is_published': True,
            'cc_textile_bundle_id': bundle.id,
        })
        bundle.product_tmpl_id = template.id
        return template

    def _create_group(self, templates, kind='colour'):
        return self.env['cc.textile.design.family'].create({
            'member_ids': [
                Command.create({
                    'product_tmpl_id': template.id,
                    'kind': kind,
                    'sequence': index * 10,
                })
                for index, template in enumerate(templates, start=1)
            ],
        })

    # ------------------------------------------------------------------
    # Linking from the product form
    # ------------------------------------------------------------------

    def test_adding_a_product_links_it_both_ways(self):
        """The reciprocity, with no mirrored writes: one shared list."""
        self.pink.action_cc_textile_link_design()
        self.pink.cc_textile_design_ids = [
            Command.create({'product_tmpl_id': self.rust.id}),
            Command.create({'product_tmpl_id': self.firozi.id}),
        ]

        self.assertEqual(self.rust.cc_textile_design_family_id,
                         self.pink.cc_textile_design_family_id)
        # Rust and Firozi were only ever added to Pink's list, yet each of them
        # now sees all three.
        self.assertEqual(len(self.firozi.cc_textile_design_ids), 3)
        self.assertEqual(self.rust.cc_textile_design_ids.product_tmpl_id, self.kits)

    def test_product_form_adds_a_sibling(self):
        """Drive the product form the way the web client does.

        Regression guard: a readonly product column would be stripped from the
        create payload and every save would die with "Missing required value
        for the field 'Product'". Form applies the same rule.
        """
        self.pink.action_cc_textile_link_design()
        with Form(self.pink) as form:
            with form.cc_textile_design_ids.new() as line:
                line.product_tmpl_id = self.rust

        self.assertEqual(len(self.pink.cc_textile_design_ids), 2)
        # The onchange filled the value straight from the kit's garments.
        added = self.pink.cc_textile_design_ids.filtered(
            lambda member: member.product_tmpl_id == self.rust
        )
        self.assertEqual(added.value_label, 'Rust')

    def test_removing_the_last_member_removes_the_group(self):
        group = self._create_group(self.pink | self.rust)
        group.member_ids.unlink()
        self.assertFalse(group.exists())

    # ------------------------------------------------------------------
    # Website payload
    # ------------------------------------------------------------------

    def test_row_marks_the_current_product(self):
        self._create_group(self.kits)
        rows = self.rust._cc_textile_get_design_family_rows()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['heading'], 'Colour')
        self.assertEqual(rows[0]['current_label'], 'Rust')
        current = [member for member in rows[0]['members'] if member['is_current']]
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]['product_tmpl_id'], self.rust.id)

    def test_member_order_follows_sequence(self):
        group = self._create_group(self.kits)
        expected = [self.firozi.id, self.pink.id, self.rust.id]
        for sequence, template_id in enumerate(expected, start=1):
            group.member_ids.filtered(
                lambda member: member.product_tmpl_id.id == template_id
            ).sequence = sequence

        rows = self.pink._cc_textile_get_design_family_rows()
        self.assertEqual([member['product_tmpl_id'] for member in rows[0]['members']], expected)

    def test_colour_and_size_rows_in_reading_order(self):
        """One group, two kinds of row: a product appears in each row it has a line for."""
        self.env['cc.textile.design.family'].create({
            'member_ids': [
                Command.create({'product_tmpl_id': template.id, 'kind': kind})
                for kind in ('colour', 'size')
                for template in (self.pink, self.rust)
            ],
        })
        rows = self.pink._cc_textile_get_design_family_rows()
        self.assertEqual([row['kind'] for row in rows], ['colour', 'size'])
        self.assertEqual([row['heading'] for row in rows], ['Colour', 'Size'])

    def test_single_member_row_renders_nothing(self):
        self._create_group(self.pink)
        self.assertEqual(self.pink._cc_textile_get_design_family_rows(), [])

    def test_product_without_group_returns_empty(self):
        self.assertEqual(self.pink._cc_textile_get_design_family_rows(), [])

    def test_unpublished_member_is_dropped(self):
        self._create_group(self.kits)
        self.firozi.is_published = False
        self.assertEqual(len(self.pink._cc_textile_get_design_family_rows()[0]['members']), 2)

        # Down to one visible sibling, the whole row goes.
        self.rust.is_published = False
        self.assertEqual(self.pink._cc_textile_get_design_family_rows(), [])

    def test_archived_member_is_dropped(self):
        group = self._create_group(self.kits)
        self.firozi.active = False

        self.assertEqual(len(self.pink._cc_textile_get_design_family_rows()[0]['members']), 2)
        # Archiving the product must not destroy the link itself.
        self.assertEqual(len(group.member_ids), 3)

    def test_b2b_hidden_member_is_dropped(self):
        """The anti-404 guarantee: never link to a page the visitor cannot open."""
        retailer_type = self.env.ref('cc_textile_customer_approval.customer_type_retailer')
        wholesaler_type = self.env.ref('cc_textile_customer_approval.customer_type_wholesaler')
        retailer = new_test_user(
            self.env,
            login='cc_textile_design_family_retailer',
            groups='base.group_portal',
            password='password',
        )
        retailer.partner_id.write({
            'cc_textile_customer_type_id': retailer_type.id,
            'cc_textile_approval_state': 'approved',
            'cc_textile_details_submitted': True,
        })
        self.kits.cc_textile_visible_customer_type_ids = [
            Command.set((retailer_type | wholesaler_type).ids)
        ]
        self.firozi.cc_textile_visible_customer_type_ids = [Command.set(wholesaler_type.ids)]
        self._create_group(self.kits)

        with MockRequest(self.env(user=retailer), website=self.website):
            rows = self.pink.with_user(retailer)._cc_textile_get_design_family_rows()

        self.assertEqual(len(rows), 1)
        self.assertNotIn(
            self.firozi.id, [member['product_tmpl_id'] for member in rows[0]['members']],
        )

    def test_payload_carries_no_price_data(self):
        """Agent safety is structural: there is no price to leak."""
        self._create_group(self.kits)
        rows = self.pink._cc_textile_get_design_family_rows()

        keys = set(rows[0])
        for member in rows[0]['members']:
            keys |= set(member)
        for key in keys:
            self.assertNotIn('price', key)
            self.assertNotIn('amount', key)
            self.assertNotIn('currency', key)

    def test_image_holder_falls_back_to_ecommerce_media(self):
        red_dot = (
            b'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
        )
        self._create_group(self.kits)
        self.rust.product_template_image_ids = [
            Command.create({'name': 'Extra', 'image_1920': red_dot}),
        ]

        members = {
            member['product_tmpl_id']: member
            for member in self.pink._cc_textile_get_design_family_rows()[0]['members']
        }
        # No main image and no media at all -> the template renders the dot.
        self.assertFalse(members[self.pink.id]['image_holder'])
        # No main image but eCommerce media -> that media is the thumbnail.
        self.assertEqual(members[self.rust.id]['image_holder']._name, 'product.image')

    # ------------------------------------------------------------------
    # Auto-fill
    # ------------------------------------------------------------------

    def test_autofill_from_bundle_kit(self):
        group = self._create_group(self.kits)
        values = {
            member.product_tmpl_id.id: (member.value_label, member.value_swatch)
            for member in group.member_ids
        }
        self.assertEqual(values[self.pink.id], ('Pink', COLOUR_SWATCHES['pink']))
        self.assertEqual(values[self.rust.id], ('Rust', COLOUR_SWATCHES['rust']))

    def test_autofill_from_template_attribute_lines(self):
        single_colour = self.env['product.template'].create({
            'name': 'Single Colour Kurti',
            'is_published': True,
            'attribute_line_ids': [
                Command.create({
                    'attribute_id': self.colour_attribute.id,
                    'value_ids': [Command.set(self.colour_attribute.value_ids[0].ids)],
                }),
            ],
        })
        group = self._create_group(self.pink | single_colour)
        member = group.member_ids.filtered(
            lambda line: line.product_tmpl_id == single_colour
        )
        self.assertEqual(member.value_label, 'Pink')

    def test_autofill_uses_html_color_over_swatch_map(self):
        self.colour_attribute.value_ids.filtered(
            lambda value: value.name == 'Pink'
        ).html_color = '#123456'
        group = self._create_group(self.kits)
        member = group.member_ids.filtered(lambda line: line.product_tmpl_id == self.pink)
        self.assertEqual(member.value_swatch, '#123456')

    def test_autofill_never_overwrites_manual_value(self):
        group = self._create_group(self.kits)
        member = group.member_ids.filtered(lambda line: line.product_tmpl_id == self.pink)
        member.value_label = 'Blush Pink'

        member._cc_textile_fill_missing_values()
        self.assertEqual(member.value_label, 'Blush Pink')

        # Cleared by hand, it is filled again.
        member.value_label = False
        member._cc_textile_fill_missing_values()
        self.assertEqual(member.value_label, 'Pink')

    def test_size_row_autofills_size_not_colour(self):
        group = self._create_group(self.pink | self.rust, kind='size')
        member = group.member_ids.filtered(lambda line: line.product_tmpl_id == self.pink)
        self.assertEqual(member.value_label, 'M')
        # A size has no colour, so no meaningless dot.
        self.assertFalse(member.value_swatch)

    # ------------------------------------------------------------------
    # Integrity
    # ------------------------------------------------------------------

    def test_product_cannot_join_two_groups(self):
        self._create_group(self.kits)
        with self.assertRaises(ValidationError):
            self._create_group(self.pink | self.rust)

    def test_member_removed_when_product_deleted(self):
        group = self._create_group(self.kits)
        self.firozi.cc_textile_bundle_id.product_tmpl_id = False
        self.firozi.unlink()
        self.assertEqual(len(group.member_ids), 2)

    def test_duplicate_member_raises(self):
        group = self._create_group(self.kits)
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError):
            self.env['cc.textile.design.member'].create({
                'family_id': group.id,
                'product_tmpl_id': self.pink.id,
                'kind': 'colour',
            })
            self.env.flush_all()
