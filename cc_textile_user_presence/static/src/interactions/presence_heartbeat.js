import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";
import { rpc } from "@web/core/network/rpc";
import { session } from "@web/session";

const HEARTBEAT_INTERVAL_MS = 60000;

// Website/portal pages don't run Odoo's websocket presence sender, so a
// logged-in customer would otherwise never appear online in the backend. Keep
// their presence fresh with a lightweight heartbeat. Anonymous (public)
// visitors are skipped -- only known logged-in website users ping.
export class CCTextilePresenceHeartbeat extends Interaction {
    static selector = "#wrapwrap";

    start() {
        if (session.is_website_user !== false) {
            return;
        }
        this._ping();
        const interval = window.setInterval(() => this._ping(), HEARTBEAT_INTERVAL_MS);
        this.registerCleanup(() => window.clearInterval(interval));
    }

    _ping() {
        this.waitFor(rpc("/cc_textile/presence/ping")).catch(() => {});
    }
}

registry
    .category("public.interactions")
    .add("cc_textile_user_presence.presence_heartbeat", CCTextilePresenceHeartbeat);
