import { browser } from "@web/core/browser/browser";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";

const CHECK_INTERVAL_MS = 30000;

// When the same user logs in on another device, this session is ended on the
// server. Notice it without waiting for a click: poll while the tab is visible
// and reload once the session is gone, which lands on the login page (backend)
// or the logged-out website (frontend).
export const singleSessionService = {
    start() {
        if (!user.userId) {
            return;
        }
        let checking = false;
        const check = async () => {
            if (checking || document.visibilityState !== "visible") {
                return;
            }
            checking = true;
            try {
                const loggedIn = await rpc("/cc_textile/single_session/check", {}, { silent: true });
                if (loggedIn === false) {
                    browser.location.reload();
                }
            } catch {
                // Offline or server restarting: try again on the next tick.
            } finally {
                checking = false;
            }
        };
        browser.setInterval(check, CHECK_INTERVAL_MS);
        document.addEventListener("visibilitychange", check);
    },
};

registry.category("services").add("cc_textile_single_session", singleSessionService);
