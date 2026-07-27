from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    cc_discount_account_id = fields.Many2one(
        "account.account",
        string="Customer Discount / Kasar Account",
        domain="[('account_type', 'not in', ('asset_receivable', 'liability_payable')), ('active', '=', True)]",
        help="Default account used to book customer discounts / kasar given while "
        "registering an invoice payment.",
    )
    cc_vendor_discount_account_id = fields.Many2one(
        "account.account",
        string="Vendor Discount / Kasar Account",
        domain="[('account_type', 'not in', ('asset_receivable', 'liability_payable')), ('active', '=', True)]",
        help="Default account used to book vendor discounts / kasar taken while "
        "registering a vendor bill payment. A discount from a vendor is income, so "
        "this is normally an income account.",
    )

    def _cc_textile_get_discount_account(self, is_vendor=False):
        """Return (and provision on first use) the discount account of this company.

        The post-init hook provisions these accounts up front, but it cannot always
        succeed: modules that add required fields to account.account (enterprise
        account_asset and its required ``create_asset``) load after this one, so a
        create during the hook can hit a not-null column the ORM does not yet know
        about. Provisioning again here — from a normal user action, with the whole
        registry loaded — is the reliable path.
        """
        # Local import: hooks.py is a plain module, not part of the ORM registry.
        from odoo.addons.cc_textile_payment_discount.hooks import (
            _cc_provision_discount_account,
            _cc_provision_vendor_discount_account,
        )

        self.ensure_one()
        field_name = "cc_vendor_discount_account_id" if is_vendor else "cc_discount_account_id"
        root = self.root_id or self
        account = self[field_name] or root[field_name]
        if account:
            return account

        provision = _cc_provision_vendor_discount_account if is_vendor else _cc_provision_discount_account
        account = provision(self.env, root)
        if not account:
            return account
        if not root[field_name]:
            root.sudo()[field_name] = account.id
        if not self[field_name]:
            self.sudo()[field_name] = account.id
        return account
