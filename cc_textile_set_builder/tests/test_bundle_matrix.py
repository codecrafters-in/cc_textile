import json

from odoo.fields import Command
from odoo.tests import tagged, TransactionCase


@tagged('post_install', '-at_install', 'cc_textile_set_builder')
class TestTextileBundleMatrix(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.color_attribute = cls.env['product.attribute'].create({
            'name': 'Test Color',
            'sequence': 1,
            'value_ids': [
                Command.create({'name': 'Black', 'sequence': 1}),
                Command.create({'name': 'Red', 'sequence': 2}),
                Command.create({'name': 'Blue', 'sequence': 3}),
            ],
        })
        cls.size_attribute = cls.env['product.attribute'].create({
            'name': 'Test Size',
            'sequence': 2,
            'value_ids': [
                Command.create({'name': 'M', 'sequence': 1}),
                Command.create({'name': 'XL', 'sequence': 2}),
            ],
        })
        cls.kurti_template = cls.env['product.template'].create({
            'name': 'Matrix Kurti',
            'attribute_line_ids': [
                Command.create({
                    'attribute_id': cls.color_attribute.id,
                    'value_ids': [Command.set(cls.color_attribute.value_ids.ids)],
                }),
                Command.create({
                    'attribute_id': cls.size_attribute.id,
                    'value_ids': [Command.set(cls.size_attribute.value_ids.ids)],
                }),
            ],
        })
        cls.plain_product = cls.env['product.product'].create({'name': 'Matrix Dupatta'})

    def _variant(self, color_name, size_name):
        return self.kurti_template.product_variant_ids.filtered(
            lambda variant: {color_name, size_name} <= set(
                variant.product_template_attribute_value_ids.mapped('name')
            )
        )[:1]

    def _create_bundle(self, line_commands):
        return self.env['cc.textile.bundle'].create({
            'name': 'Matrix Bundle',
            'code': 'TEST-MATRIX',
            'line_ids': line_commands,
        })

    def _cells(self, matrix):
        """``{(row name, column name): cell}`` for readable assertions."""
        return {
            (row['name'], column['name']): cell
            for row in matrix['rows']
            for column, cell in zip(matrix['columns'], row['cells'])
        }

    def test_matrix_axes_and_cells(self):
        bundle = self._create_bundle([
            Command.create({'product_id': self._variant('Black', 'XL').id, 'quantity': 2.0}),
            Command.create({'product_id': self._variant('Red', 'M').id, 'quantity': 1.0}),
            Command.create({'product_id': self.plain_product.id, 'quantity': 1.0}),
        ])
        matrix = bundle._cc_textile_get_website_matrix_data()

        # Sizes read across the columns, colours down the rows.
        self.assertEqual(matrix['col_attribute'], 'Test Size')
        self.assertEqual(matrix['row_attribute'], 'Test Color')
        # Only used values appear, ordered by attribute value sequence.
        self.assertEqual([column['name'] for column in matrix['columns']], ['M', 'XL'])
        self.assertEqual([row['name'] for row in matrix['rows']], ['Black', 'Red'])

        cells = self._cells(matrix)
        self.assertEqual(cells[('Black', 'XL')]['qty'], 2.0)
        self.assertEqual(cells[('Red', 'M')]['qty'], 1.0)
        self.assertEqual(cells[('Black', 'M')]['qty'], 0.0)
        self.assertEqual(cells[('Red', 'XL')]['qty'], 0.0)

        # The colour rows carry a swatch, the size columns don't.
        self.assertTrue(all(row['swatch'] for row in matrix['rows']))
        self.assertFalse(any(column['swatch'] for column in matrix['columns']))

        self.assertEqual([extra['name'] for extra in matrix['extras']], ['Matrix Dupatta'])
        self.assertEqual(matrix['total']['qty'], 4.0)
        self.assertEqual(matrix['total']['label'], '4')

    def test_matrix_merges_duplicate_cells(self):
        variant = self._variant('Black', 'XL')
        bundle = self._create_bundle([
            Command.create({'product_id': variant.id, 'quantity': 1.0}),
            Command.create({'product_id': variant.id, 'quantity': 2.0}),
            Command.create({'product_id': self._variant('Red', 'M').id, 'quantity': 1.0}),
        ])
        cells = self._cells(bundle._cc_textile_get_website_matrix_data())
        self.assertEqual(cells[('Black', 'XL')]['qty'], 3.0)
        self.assertEqual(cells[('Black', 'XL')]['label'], '3')
        self.assertEqual(cells[('Red', 'M')]['qty'], 1.0)

    def test_matrix_colours_take_the_columns_when_sizes_are_uniform(self):
        """With a single size there is nothing to spread across the columns."""
        bundle = self._create_bundle([
            Command.create({'product_id': self._variant('Black', 'XL').id, 'quantity': 1.0}),
            Command.create({'product_id': self._variant('Red', 'XL').id, 'quantity': 2.0}),
        ])
        matrix = bundle._cc_textile_get_website_matrix_data()

        self.assertEqual(matrix['col_attribute'], 'Test Color')
        self.assertFalse(matrix['row_attribute'])
        self.assertEqual([column['name'] for column in matrix['columns']], ['Black', 'Red'])
        self.assertTrue(all(column['swatch'] for column in matrix['columns']))
        self.assertEqual([cell['qty'] for cell in matrix['rows'][0]['cells']], [1.0, 2.0])

    def test_uniform_components_return_empty(self):
        """Same colour and same size everywhere -> a 1x1 table says nothing."""
        variant = self._variant('Black', 'XL')
        bundle = self._create_bundle([
            Command.create({'product_id': variant.id, 'quantity': 1.0}),
        ])
        self.assertEqual(bundle._cc_textile_get_website_matrix_data(), {})

    def _create_set_option_product(self, textile_set, color_name, size_name):
        color_value = self.color_attribute.value_ids.filtered(lambda value: value.name == color_name)
        size_value = self.size_attribute.value_ids.filtered(lambda value: value.name == size_name)
        product = self.env['product.product'].create({
            'name': '101 Design Set - color: %s / size: %s' % (color_name, size_name),
        })
        option = self.env['cc.textile.set.option'].create({
            'set_id': textile_set.id,
            'name': product.display_name,
            'option_key': json.dumps({
                str(self.color_attribute.id): color_value.id,
                str(self.size_attribute.id): size_value.id,
            }),
            'product_tmpl_id': product.product_tmpl_id.id,
            'product_id': product.id,
        })
        product.product_tmpl_id.cc_textile_set_option_id = option
        return product

    def test_matrix_from_set_option_products(self):
        textile_set = self.env['cc.textile.set'].create({
            'name': '101 Design',
            'code': 'TEST-MATRIX-SET',
        })
        bundle = self._create_bundle([
            Command.create({
                'product_id': self._create_set_option_product(textile_set, color, size).id,
                'quantity': 1.0,
            })
            for color in ('Black', 'Red')
            for size in ('M', 'XL')
        ])
        matrix = bundle._cc_textile_get_website_matrix_data()

        self.assertEqual(matrix['col_attribute'], 'Test Size')
        self.assertEqual(matrix['row_attribute'], 'Test Color')
        self.assertEqual([column['name'] for column in matrix['columns']], ['M', 'XL'])
        self.assertEqual([row['name'] for row in matrix['rows']], ['Black', 'Red'])
        self.assertTrue(all(
            cell['qty'] == 1.0 for row in matrix['rows'] for cell in row['cells']
        ))
        self.assertFalse(matrix['extras'])

    def _create_set_kit(self, color_name, size_name):
        """A member set as the bundle composer builds it.

        The kit product is a plain single-variant template -- the colour and
        size only exist on the garments the kit contains.
        """
        product = self.env['product.product'].create({
            'name': 'Matrix Set %s %s' % (size_name, color_name),
        })
        kit = self.env['cc.textile.bundle'].create({
            'name': product.name,
            'code': 'TEST-MATRIX-KIT-%s-%s' % (color_name, size_name),
            'kind': 'set',
            'product_tmpl_id': product.product_tmpl_id.id,
            'product_id': product.id,
            'line_ids': [
                # Kurti and bottom carry both attributes, the dupatta only the
                # colour -- the set is still unambiguously that colour and size.
                Command.create({'product_id': self._variant(color_name, size_name).id, 'quantity': 1.0}),
                Command.create({'product_id': self._variant(color_name, size_name).id, 'quantity': 1.0}),
                Command.create({'product_id': self.plain_product.id, 'quantity': 1.0}),
            ],
        })
        product.product_tmpl_id.cc_textile_bundle_id = kit
        return product

    def test_matrix_from_member_set_kits(self):
        """A bundle of set kits reads colour/size off the garments inside them."""
        bundle = self._create_bundle([
            Command.create({'product_id': self._create_set_kit('Red', size).id, 'quantity': 1.0})
            for size in ('M', 'XL')
        ])
        matrix = bundle._cc_textile_get_website_matrix_data()

        self.assertEqual(matrix['col_attribute'], 'Test Size')
        self.assertEqual(matrix['row_attribute'], 'Test Color')
        self.assertEqual([column['name'] for column in matrix['columns']], ['M', 'XL'])
        self.assertEqual([row['name'] for row in matrix['rows']], ['Red'])
        # A Kurti+Bottom+Dupatta set is ONE piece (an outfit), not 3.
        self.assertEqual([cell['qty'] for cell in matrix['rows'][0]['cells']], [1.0, 1.0])
        self.assertEqual(matrix['total']['qty'], 2.0)
        self.assertEqual(bundle._cc_textile_piece_count(), 2.0)
        self.assertEqual(bundle._cc_textile_set_count(), 2.0)
        # A set holding 2 kurtis counts as 2 pieces.
        set_kit = bundle.member_set_ids[:1]
        set_kit.line_ids[:1].quantity = 2.0
        self.assertEqual(set_kit._cc_textile_piece_count(), 2.0)
        self.assertEqual(bundle._cc_textile_piece_count(), 3.0)
        self.assertFalse(matrix['extras'])

    def test_mixed_size_kit_drops_the_ambiguous_attribute(self):
        """A kit holding two sizes isn't one size, so Size can't describe it."""
        product = self.env['product.product'].create({'name': 'Matrix Mixed Kit'})
        kit = self.env['cc.textile.bundle'].create({
            'name': product.name,
            'code': 'TEST-MATRIX-KIT-MIXED',
            'kind': 'set',
            'product_tmpl_id': product.product_tmpl_id.id,
            'product_id': product.id,
            'line_ids': [
                Command.create({'product_id': self._variant('Red', 'M').id, 'quantity': 1.0}),
                Command.create({'product_id': self._variant('Red', 'XL').id, 'quantity': 1.0}),
            ],
        })
        values = kit._cc_textile_kit_attribute_values()
        self.assertEqual([attribute.name for attribute in values], ['Test Color'])
        self.assertEqual(values[self.color_attribute].name, 'Red')

    def test_no_attributes_returns_empty(self):
        bundle = self._create_bundle([
            Command.create({'product_id': self.plain_product.id, 'quantity': 2.0}),
        ])
        self.assertEqual(bundle._cc_textile_get_website_matrix_data(), {})
