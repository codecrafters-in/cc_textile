import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";

const FLUSH_INTERVAL_MS = 30000;
const MAX_FLUSH_SECONDS = 5 * 60;

export class ProductTimeSpent extends Interaction {
    static selector = ".o_wsale_product_page";

    setup() {
        this.productDetailEl = this.el.querySelector("#product_detail");
        this.pendingSeconds = 0;
        this.pendingOpenCount = 1;
        this.activeProductId = this._getProductId();
        this.visibleSince = document.visibilityState === "visible" ? Date.now() : null;
    }

    start() {
        if (!this._isTrackable()) {
            return;
        }
        this.addListener(document, "visibilitychange", this._onVisibilityChange.bind(this));
        this.addListener(window, "pagehide", () => this._flush(true));
        this.addListener(this.el, "change", this._onProductChange.bind(this));
        const flushInterval = window.setInterval(() => this._flush(), FLUSH_INTERVAL_MS);
        this.registerCleanup(() => window.clearInterval(flushInterval));
    }

    _isTrackable() {
        return Boolean(parseInt(this.productDetailEl?.dataset.viewTrack || "0"));
    }

    _getProductId() {
        const inputEl = this.el.querySelector('input.product_id[name="product_id"]');
        return parseInt(inputEl?.value || "0") || 0;
    }

    _onProductChange(ev) {
        if (!(ev.target instanceof Element) || !ev.target.matches('input.product_id[name="product_id"]')) {
            return;
        }
        this._flush();
        this.activeProductId = this._getProductId();
    }

    _onVisibilityChange() {
        if (document.visibilityState === "hidden") {
            this._flush(true);
        } else {
            this.visibleSince = Date.now();
        }
    }

    _collectVisibleSeconds() {
        if (!this.visibleSince) {
            return;
        }
        const now = Date.now();
        this.pendingSeconds += Math.max(0, (now - this.visibleSince) / 1000);
        this.visibleSince = document.visibilityState === "visible" ? now : null;
    }

    _flush(useBeacon = false) {
        this._collectVisibleSeconds();
        const seconds = Math.min(Math.floor(this.pendingSeconds), MAX_FLUSH_SECONDS);
        const openCount = this.pendingOpenCount;
        const productId = this.activeProductId || this._getProductId();
        if ((!seconds && !openCount) || !productId) {
            return;
        }
        this.pendingSeconds = 0;
        this.pendingOpenCount = 0;

        const payload = {
            product_id: productId,
            time_spent_seconds: seconds,
            cc_textile_open_count: openCount,
        };
        if (useBeacon && navigator.sendBeacon) {
            navigator.sendBeacon(
                "/shop/products/recently_viewed_update",
                new Blob([JSON.stringify({ params: payload })], { type: "application/json" })
            );
            return;
        }
        this.waitFor(rpc("/shop/products/recently_viewed_update", payload)).catch(() => {});
    }
}

registry
    .category("public.interactions")
    .add("cc_textile_website_product_tracking.product_time_spent", ProductTimeSpent);
