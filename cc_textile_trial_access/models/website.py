from odoo import _, models


class Website(models.Model):
    _inherit = "website"

    def cc_textile_trial_visitor(self):
        """Partner of the current visitor when they are browsing on a trial.

        Empty for everyone else -- public visitors, internal users and properly
        approved customers -- so the browse-only guards only ever bite the
        previewing customer.
        """
        empty = self.env["res.partner"]
        user = self.env.user
        if user._is_public() or user._is_internal():
            return empty
        partner = user.partner_id
        if not partner or not partner.cc_textile_trial_is_browse_only():
            return empty
        return partner

    def cc_textile_is_trial_visitor(self):
        return bool(self.cc_textile_trial_visitor())

    def cc_textile_trial_expires_at(self):
        visitor = self.cc_textile_trial_visitor()
        if not visitor:
            return False
        target = visitor._cc_textile_trial_target()
        return visitor.cc_textile_trial_expires_at or target.cc_textile_trial_expires_at

    def cc_textile_trial_contact_phone(self):
        return self.env["res.partner"].sudo()._cc_textile_trial_contact_phone()

    def cc_textile_trial_notice(self):
        """The "you can look but not order yet" line, with the number to call."""
        phone = self.cc_textile_trial_contact_phone()
        if phone:
            return _(
                "This is trial access — you can browse products and prices, but "
                "ordering is not enabled yet. Please call us on %s to get "
                "ordering access.",
                phone,
            )
        return _(
            "This is trial access — you can browse products and prices, but "
            "ordering is not enabled yet. Please call us to get ordering access."
        )
