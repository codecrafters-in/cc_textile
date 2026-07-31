from odoo.fields import Command
from odoo.tests import HttpCase, new_test_user, tagged


@tagged('post_install', '-at_install', 'cc_textile_design_family')
class TestTextileDesignFamilyPage(HttpCase):
    """Smoke test for the QWeb block itself.

    The xpath anchor is shared with two other modules and the markup is never
    exercised by the payload tests, so without this a core rename or a broken
    t-field would only surface in a browser.
    """

    def test_product_page_renders_the_row(self):
        colour = self.env['product.attribute'].create({
            'name': 'Page Color',
            'value_ids': [
                Command.create({'name': 'Pink'}),
                Command.create({'name': 'Rust'}),
            ],
        })
        garment = self.env['product.template'].create({
            'name': 'Page Kurti',
            'attribute_line_ids': [
                Command.create({
                    'attribute_id': colour.id,
                    'value_ids': [Command.set(colour.value_ids.ids)],
                }),
            ],
        })
        templates = self.env['product.template']
        for value in colour.value_ids:
            bundle = self.env['cc.textile.bundle'].create({
                'name': 'Page Design %s' % value.name,
                'code': 'TEST-PAGE-%s' % value.name,
                'line_ids': [
                    Command.create({
                        'product_id': garment.product_variant_ids.filtered(
                            lambda variant: value.name in
                            variant.product_template_attribute_value_ids.mapped('name')
                        )[:1].id,
                        'quantity': 1.0,
                    }),
                ],
            })
            templates |= self.env['product.template'].create({
                'name': 'Page Design %s' % value.name,
                'sale_ok': True,
                'is_published': True,
                'cc_textile_bundle_id': bundle.id,
            })
        self.env['cc.textile.design.family'].create({
            'member_ids': [
                Command.create({'product_tmpl_id': template.id})
                for template in templates
            ],
        })

        new_test_user(
            self.env,
            login='cc_textile_design_family_staff',
            groups='base.group_user',
            password='password',
        )
        self.authenticate('cc_textile_design_family_staff', 'password')

        response = self.url_open(templates[0].website_url)
        self.assertEqual(response.status_code, 200)
        # Both squares render, and exactly one of them is the current product.
        self.assertEqual(response.text.count('cc_textile_design_family_item'), 2)
        self.assertIn('cc_textile_design_family_item active', response.text)
        self.assertIn('Colour', response.text)
