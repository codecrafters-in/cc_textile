from . import models
from . import wizard


def _post_init_hook(env):
    env["res.config.settings"]._cc_textile_sync_small_bill_ui_group()
