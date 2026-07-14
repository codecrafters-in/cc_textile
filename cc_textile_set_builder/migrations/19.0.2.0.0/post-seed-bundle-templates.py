from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Seed the default set templates on upgraded databases.

    Fresh installs run the post_init_hook instead; the seeder is idempotent so
    databases that somehow ran both stay clean.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['cc.textile.bundle.template']._cc_textile_seed_default_templates()
