from odoo import fields, models

CH_GROUP = "cc_textile_ch_accounting.group_ch_accounts"


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    cc_ch_sale_journal_id = fields.Many2one(related="company_id.root_id.cc_ch_sale_journal_id", readonly=False, groups=CH_GROUP)
    cc_ch_purchase_journal_id = fields.Many2one(related="company_id.root_id.cc_ch_purchase_journal_id", readonly=False, groups=CH_GROUP)
    cc_ch_cash_journal_id = fields.Many2one(related="company_id.root_id.cc_ch_cash_journal_id", readonly=False, groups=CH_GROUP)
    cc_ch_bank_journal_id = fields.Many2one(related="company_id.root_id.cc_ch_bank_journal_id", readonly=False, groups=CH_GROUP)
    cc_ch_misc_journal_id = fields.Many2one(related="company_id.root_id.cc_ch_misc_journal_id", readonly=False, groups=CH_GROUP)
    cc_ch_receivable_account_id = fields.Many2one(related="company_id.root_id.cc_ch_receivable_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_payable_account_id = fields.Many2one(related="company_id.root_id.cc_ch_payable_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_income_account_id = fields.Many2one(related="company_id.root_id.cc_ch_income_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_expense_account_id = fields.Many2one(related="company_id.root_id.cc_ch_expense_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_opening_account_id = fields.Many2one(related="company_id.root_id.cc_ch_opening_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_cash_expense_account_id = fields.Many2one(related="company_id.root_id.cc_ch_cash_expense_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_deduction_account_id = fields.Many2one(related="company_id.root_id.cc_ch_deduction_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_discount_received_account_id = fields.Many2one(related="company_id.root_id.cc_ch_discount_received_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_commission_account_id = fields.Many2one(related="company_id.root_id.cc_ch_commission_account_id", readonly=False, groups=CH_GROUP)
    cc_ch_book_commission = fields.Boolean(related="company_id.root_id.cc_ch_book_commission", readonly=False, groups=CH_GROUP)
    cc_ch_wt_cash_account_ids = fields.Many2many(related="company_id.root_id.cc_ch_wt_cash_account_ids", readonly=False, groups=CH_GROUP)
    cc_ch_upi_journal_method = fields.Selection(related="company_id.root_id.cc_ch_upi_journal_method", readonly=False, groups=CH_GROUP)
    cc_ch_other_journal_method = fields.Selection(related="company_id.root_id.cc_ch_other_journal_method", readonly=False, groups=CH_GROUP)

    def action_cc_ch_setup_books(self):
        self.company_id.action_cc_ch_setup_books()
        return {"type": "ir.actions.client", "tag": "reload"}

    def action_cc_ch_backfill(self):
        result = self.env["cc.textile.ch.sync"]._cc_ch_backfill(self.company_id)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "CH Books",
                "message": result,
                "type": "success",
                "sticky": True,
            },
        }
