import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";

// Ctrl+Alt+Shift+H, or Cmd+Ctrl+Shift+H on Mac (the hotkey service maps Mac's
// Ctrl to "alt" and Cmd to "control"). Modifiers must be in this order.
const HOTKEY = "alt+control+shift+h";
const RELOAD_NOTIFICATION = "cc_textile_access_shortcut/reload";

export const accessShortcutService = {
    dependencies: ["bus_service", "hotkey", "orm"],

    start(env, { bus_service, hotkey, orm }) {
        // Pages of every user reload once access is removed, so menus and
        // buttons the user just lost do not stay on screen.
        bus_service.subscribe(RELOAD_NOTIFICATION, () => browser.location.reload());
        bus_service.start();

        if (!user.isInternalUser) {
            return;
        }
        let running = false;
        hotkey.add(
            HOTKEY,
            async () => {
                if (running) {
                    return;
                }
                running = true;
                try {
                    await orm.call("res.users", "cc_textile_disable_bill_access", []);
                    browser.location.reload();
                } finally {
                    running = false;
                }
            },
            { global: true, bypassEditableProtection: true }
        );
    },
};

registry.category("services").add("cc_textile_access_shortcut", accessShortcutService);
