def post_init_hook(env):
    """Protect the shop immediately after installation using Odoo's native gate."""
    env["website"].search([]).write({"ecommerce_access": "logged_in"})
