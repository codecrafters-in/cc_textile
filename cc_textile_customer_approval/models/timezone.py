from odoo import api, models


LEGACY_TIMEZONE_ALIASES = {
    "Asia/Calcutta": "Asia/Kolkata",
}


def normalize_timezone(value):
    return LEGACY_TIMEZONE_ALIASES.get(value, value)


def normalize_timezone_vals(vals):
    if vals.get("tz") in LEGACY_TIMEZONE_ALIASES:
        vals = dict(vals)
        vals["tz"] = normalize_timezone(vals["tz"])
    return vals


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [normalize_timezone_vals(vals) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        return super().write(normalize_timezone_vals(vals))


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [normalize_timezone_vals(vals) for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        return super().write(normalize_timezone_vals(vals))
