from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.cc_textile_access_shortcut.models.res_users import ACCESS_GROUP_XMLIDS


@tagged("post_install", "-at_install", "cc_textile_access_shortcut")
class TestAccessShortcut(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.access_groups = cls.env["res.groups"]
        cls.access_xmlids = [xmlid for xmlid in ACCESS_GROUP_XMLIDS if cls.env.ref(xmlid, raise_if_not_found=False)]
        for xmlid in cls.access_xmlids:
            cls.access_groups |= cls.env.ref(xmlid)
        cls.clerk = new_test_user(cls.env, login="cc_shortcut_clerk", groups="base.group_user")
        cls.manager = new_test_user(cls.env, login="cc_shortcut_manager", groups="base.group_user")
        cls.portal_user = new_test_user(cls.env, login="cc_shortcut_portal", groups="base.group_portal")
        cls.access_groups.write({"user_ids": [Command.link(cls.manager.id), Command.link(cls.env.ref("base.user_admin").id)]})

    def test_internal_user_turns_off_access_for_everyone(self):
        self.assertTrue(self.manager.has_group(ACCESS_GROUP_XMLIDS[0]))
        # A user without these rights can still use the shortcut.
        self.env["res.users"].with_user(self.clerk).cc_textile_disable_bill_access()
        self.assertFalse(self.access_groups.user_ids)
        for xmlid in self.access_xmlids:
            self.assertFalse(self.manager.has_group(xmlid))
            self.assertFalse(self.env.ref("base.user_admin").has_group(xmlid))

    def test_portal_user_cannot_use_it(self):
        with self.assertRaises(AccessError):
            self.env["res.users"].with_user(self.portal_user).cc_textile_disable_bill_access()
        self.assertIn(self.manager, self.access_groups.user_ids)
