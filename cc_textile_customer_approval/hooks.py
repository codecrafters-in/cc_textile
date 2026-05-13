def post_init_hook(env):
    """Use Odoo's native logged-in shop gate before applying approval state checks."""
    env["website"].search([]).write({"ecommerce_access": "logged_in"})
    env["res.partner"].search([("tz", "=", "Asia/Calcutta")]).write({"tz": "Asia/Kolkata"})
