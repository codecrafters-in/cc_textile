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

    def test_matrix_axes_and_cells(self):
        bundle = self._create_bundle([
            Command.create({'product_id': self._variant('Black', 'XL').id, 'quantity': 2.0}),
            Command.create({'product_id': self._variant('Red', 'M').id, 'quantity': 1.0}),
            Command.create({'product_id': self.plain_product.id, 'quantity': 1.0}),
        ])
        matrix = bundle._cc_textile_get_website_matrix_data()

        # Color has 3 values, Size has 2 -> color is the column axis.
        self.assertEqual(matrix['col_attribute'], 'Test Color')
        self.assertEqual(matrix['row_attribute'], 'Test Size')
        # Only used values appear, ordered by attribute value sequence.
        self.assertEqual(matrix['columns'], ['Black', 'Red'])
        self.assertEqual([row['name'] for row in matrix['rows']], ['M', 'XL'])

        cells = {
            (row['name'], column): cell['qty']
            for row in matrix['rows']
            for column, cell in zip(matrix['columns'], row['cells'])
        }
        self.assertEqual(cells[('XL', 'Black')], 2.0)
        self.assertEqual(cells[('M', 'Red')], 1.0)
        self.assertEqual(cells[('M', 'Black')], 0.0)
        self.assertEqual(cells[('XL', 'Red')], 0.0)

        self.assertEqual([extra['name'] for extra in matrix['extras']], ['Matrix Dupatta'])
        self.assertEqual(matrix['total']['qty'], 4.0)
        self.assertEqual(matrix['total']['label'], '4')

    def test_matrix_merges_duplicate_cells(self):
        variant = self._variant('Black', 'XL')
        bundle = self._create_bundle([
            Command.create({'product_id': variant.id, 'quantity': 1.0}),
            Command.create({'product_id': variant.id, 'quantity': 2.0}),
        ])
        matrix = bundle._cc_textile_get_website_matrix_data()
        self.assertEqual(matrix['columns'], ['Black'])
        self.assertEqual(matrix['rows'][0]['cells'][0]['qty'], 3.0)
        self.assertEqual(matrix['rows'][0]['cells'][0]['label'], '3')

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

        self.assertEqual(matrix['col_attribute'], 'Test Color')
        self.assertEqual(matrix['row_attribute'], 'Test Size')
        self.assertEqual(matrix['columns'], ['Black', 'Red'])
        self.assertEqual([row['name'] for row in matrix['rows']], ['M', 'XL'])
        self.assertTrue(all(
            cell['qty'] == 1.0 for row in matrix['rows'] for cell in row['cells']
        ))
        self.assertFalse(matrix['extras'])

    def test_no_attributes_returns_empty(self):
        bundle = self._create_bundle([
            Command.create({'product_id': self.plain_product.id, 'quantity': 2.0}),
        ])
        self.assertEqual(bundle._cc_textile_get_website_matrix_data(), {})
