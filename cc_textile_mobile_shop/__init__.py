from . import controllers
from . import models


def post_init_hook(env):
    """Give a fresh install a home screen built from the catalogue."""
    app = env["cc.textile.mobile.app"]._get_app()
    if app and not app.with_context(active_test=False).section_ids:
        app.sudo().fabtoryx_apply_config(app._quick_start_config(), mode="replace", dry_run=False)
