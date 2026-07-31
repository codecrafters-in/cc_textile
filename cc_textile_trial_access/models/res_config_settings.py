from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_textile_trial_duration_minutes = fields.Integer(
        string="Trial Duration (minutes)",
        config_parameter="cc_textile_trial_access.duration_minutes",
        default=120,
        help="How long a granted trial lasts. Stored in minutes so a preview can "
        "be half an hour or several days.",
    )
    cc_textile_trial_default_customer_type_id = fields.Many2one(
        "cc.textile.customer.type",
        string="Default Trial Customer Type",
        config_parameter="cc_textile_trial_access.default_customer_type_id",
        help="Pre-selected in the Grant Trial Access dialog. It decides which "
        "products the visitor sees and at which prices.",
    )
    cc_textile_trial_max_trials = fields.Integer(
        string="Trials per Customer",
        config_parameter="cc_textile_trial_access.max_trials",
        default=1,
        help="How many trials one customer may ever be granted. 0 means unlimited.",
    )
    cc_textile_trial_cooldown_days = fields.Integer(
        string="Trial Cooldown (days)",
        config_parameter="cc_textile_trial_access.cooldown_days",
        default=0,
        help="Wait this long after a trial ends before another may be granted. "
        "0 disables the wait.",
    )
    cc_textile_trial_contact_phone = fields.Char(
        string="Trial Contact Number",
        config_parameter="cc_textile_trial_access.contact_phone",
        help="Shown to trial visitors in place of the Add to Cart button, so they "
        "know who to call for ordering access.",
    )
