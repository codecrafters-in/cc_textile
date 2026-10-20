from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.cc_textile_access_shortcut.models.res_users import ACCESS_GROUP_XMLIDS

# Press the shortcut on the backend page, and report success when the page
# starts reloading (which only happens after the server removed the access).
PRESS_SHORTCUT_JS = """
(async () => {
    %(setup)s
    window.addEventListener("beforeunload", () => console.log("test successful"));
    window.dispatchEvent(new KeyboardEvent("keydown", {
        key: "H", code: "KeyH", bubbles: true, cancelable: true, %(modifiers)s
    }));
})();
"""

# The shortcut keys depend on the OS the browser reports, so each test fakes it
# regardless of the machine the tests run on.
USER_AGENT_JS = """
    Object.defineProperty(navigator, "userAgent", { get: () => "%s" });
"""
WINDOWS_USER_AGENT = USER_AGENT_JS % "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"
MAC_USER_AGENT = USER_AGENT_JS % "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15"


@tagged("post_install", "-at_install", "cc_textile_access_shortcut")
class TestAccessShortcutBrowser(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.access_groups = cls.env["res.groups"]
        for xmlid in ACCESS_GROUP_XMLIDS:
            cls.access_groups |= cls.env.ref(xmlid, raise_if_not_found=False) or cls.env["res.groups"]
        new_test_user(cls.env, login="cc_shortcut_browser", groups="base.group_user")
        cls.manager = new_test_user(cls.env, login="cc_shortcut_browser_mgr", groups="base.group_user")
        cls.access_groups.write({"user_ids": [Command.link(cls.manager.id)]})

    def _press(self, setup, modifiers):
        self.assertIn(self.manager, self.access_groups.user_ids)
        self.browser_js(
            "/odoo",
            PRESS_SHORTCUT_JS % {"setup": setup, "modifiers": modifiers},
            ready="odoo.isReady",
            login="cc_shortcut_browser",
        )
        self.assertFalse(self.access_groups.user_ids)

    def test_shortcut_windows_linux(self):
        # Ctrl + Alt + Shift + H
        self._press(WINDOWS_USER_AGENT, "ctrlKey: true, altKey: true, shiftKey: true")

    def test_shortcut_mac(self):
        # Cmd + Ctrl + Shift + H
        self._press(MAC_USER_AGENT, "metaKey: true, ctrlKey: true, shiftKey: true")
