from odoo.fields import Command
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'cc_textile_whatsapp_design_share')
class TestDesignShareTour(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        colour = cls.env['product.attribute'].create({
            'name': 'TT Colour',
            'display_type': 'color',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'TT Red'})],
        })
        size = cls.env['product.attribute'].create({
            'name': 'Size',
            'create_variant': 'always',
            'sequence': -100,
            'value_ids': [Command.create({'name': 'TT M'})],
        })
        warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1
        )
        rack = cls.env['stock.location'].create({
            'name': 'TT Rack',
            'usage': 'internal',
            'location_id': warehouse.lot_stock_id.id,
        })

        def component(name, role):
            return {
                'role_name': role,
                'garment_name': name,
                'colour_value_id': colour.value_ids[:1].id,
                'size_value_id': size.value_ids[:1].id,
                'price': 250.0,
                'cost_price': 100.0,
                'quantity': 1,
                'on_hand_qty': 10,
            }

        def set_row(label):
            return {
                'mode': 'new', 'set_name': 'Set %s' % label, 'set_price': 500,
                'quantity': 1,
                'components': [
                    component('Kurti %s' % label, 'Kurti'),
                    component('Bottom %s' % label, 'Bottom'),
                ],
            }

        action = cls.env['cc.textile.bundle.composer'].composer_create({
            'bundle_name': 'Design TT901',
            'bundle_price': 1000,
            'design_no': 'TT901',
            'location_id': rack.id,
            'sets': [set_row('TT901 A'), set_row('TT901 B')],
        })
        cls.bundle = cls.env['product.template'].browse(
            action['res_id']
        ).cc_textile_bundle_id

    def test_design_share_tour(self):
        self.start_tour(
            '/odoo/action-cc_textile_set_builder.cc_textile_bundle_action/%d' % self.bundle.id,
            'cc_textile_design_share_tour',
            login='admin',
        )
