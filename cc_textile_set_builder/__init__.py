from . import models
from . import wizard


def post_init_hook(env):
    env['cc.textile.bundle.template']._cc_textile_seed_default_templates()
