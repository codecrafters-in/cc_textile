from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_reviewer_user_ids_text = fields.Char(
        config_parameter="cc_textile_customer_approval.reviewer_user_ids",
    )
    cc_textile_reviewer_user_ids = fields.Many2many(
        "res.users",
        string="B2B Approval Reviewers",
        compute="_compute_cc_textile_reviewer_user_ids",
        inverse="_inverse_cc_textile_reviewer_user_ids",
        readonly=False,
        help="Users notified when a customer submits or resubmits B2B details.",
    )

    @api.depends("cc_textile_reviewer_user_ids_text")
    def _compute_cc_textile_reviewer_user_ids(self):
        User = self.env["res.users"]
        for settings in self:
            ids = [
                int(user_id)
                for user_id in (settings.cc_textile_reviewer_user_ids_text or "").split(",")
                if user_id.strip().isdigit()
            ]
            settings.cc_textile_reviewer_user_ids = User.browse(ids).exists()

    def _inverse_cc_textile_reviewer_user_ids(self):
        for settings in self:
            settings.cc_textile_reviewer_user_ids_text = ",".join(
                str(user_id) for user_id in settings.cc_textile_reviewer_user_ids.ids
            )
