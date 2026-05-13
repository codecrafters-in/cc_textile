from odoo.fields import Command


def post_init_hook(env):
    customer_types = env["cc.textile.customer.type"].search([("active", "=", True)])
    if customer_types:
        env["product.template"].search([]).write({
            "cc_textile_visible_customer_type_ids": [Command.set(customer_types.ids)],
        })
