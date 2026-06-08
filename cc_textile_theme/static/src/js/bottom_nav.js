import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// Keeps the mobile bottom-nav cart badge in sync with the standard website_sale
// header cart counter (`.my_cart_quantity`), which website_sale already updates
// live on add-to-cart. The badge is also rendered server-side, so it is correct
// on every page load even without this interaction.
export class CcBottomNavCart extends Interaction {
    static selector = ".cc_bottom_nav";

    setup() {
        this.badgeEl = this.el.querySelector(".cc_bottom_nav_badge");
        this.sourceEl = document.querySelector(".my_cart_quantity");
    }

    start() {
        if (!this.badgeEl || !this.sourceEl) {
            return;
        }
        this._sync();
        const observer = new MutationObserver(() => this._sync());
        observer.observe(this.sourceEl, {
            childList: true,
            characterData: true,
            subtree: true,
            attributes: true,
            attributeFilter: ["class"],
        });
        this.registerCleanup(() => observer.disconnect());
    }

    _sync() {
        const qty = parseInt((this.sourceEl.textContent || "").trim(), 10) || 0;
        this.badgeEl.textContent = qty;
        this.badgeEl.classList.toggle("d-none", qty === 0);
    }
}

registry
    .category("public.interactions")
    .add("cc_textile_theme.bottom_nav_cart", CcBottomNavCart);
