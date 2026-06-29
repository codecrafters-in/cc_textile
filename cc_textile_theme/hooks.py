import logging

_logger = logging.getLogger(__name__)


# Brand palette activated by default on install. Change it any time from
# Website > Edit > Theme > Colors (all our palettes start with "cc-").
DEFAULT_PALETTE = "cc-indigo"
WISHLIST_COMPARE_VIEW = "website_sale_comparison_wishlist.product_wishlist"


def _disable_wishlist_compare_button(env):
    """Disable Odoo's optional wishlist-comparison bridge view if installed."""
    view = env.ref(WISHLIST_COMPARE_VIEW, raise_if_not_found=False)
    if view and view.active:
        view.active = False


def post_init_hook(env):
    """Activate the default brand palette on install.

    Uses the same supported API the website editor calls when an admin picks a
    palette in Website > Edit > Theme > Colors, so buttons/links/badges adopt the
    brand colours automatically. The palettes are defined in
    ``static/src/scss/primary_variables.scss`` and the whole theme reads
    ``var(--bs-primary)``, so switching the palette recolours every screen.

    Admins remain free to change the palette afterwards from the editor.
    """
    for website in env["website"].search([]):
        try:
            env["website.assets"].with_context(
                website_id=website.id
            ).make_scss_customization(
                "/website/static/src/scss/options/user_values.scss",
                {"color-palettes-name": DEFAULT_PALETTE},
            )
        except Exception:  # pragma: no cover - never block install on theming
            _logger.warning(
                "cc_textile_theme: could not apply '%s' palette to website %s",
                DEFAULT_PALETTE,
                website.id,
                exc_info=True,
            )

    _disable_wishlist_compare_button(env)
