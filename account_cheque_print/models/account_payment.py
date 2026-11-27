from markupsafe import Markup

from odoo import _, models
from odoo.exceptions import RedirectWarning
from odoo.tools.misc import formatLang

CHEQUE_LAYOUT = 'account_cheque_print.action_report_cheque'


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def _get_cheque_format(self):
        """Return the cheque.format to use for these payments (same journal)."""
        journal = self[:1].journal_id
        company = self[:1].company_id or self.env.company
        return journal.cheque_format_id or self.env['cheque.format'].search(
            [('company_id', '=', company.id)], limit=1)

    def _get_check_layout(self):
        self.ensure_one()
        return self.journal_id.bank_check_printing_layout or self.company_id.account_check_printing_layout

    def do_print_checks(self):
        if not self or self[:1]._get_check_layout() != CHEQUE_LAYOUT:
            return super().do_print_checks()
        if not self._get_cheque_format():
            action = self.env.ref('account_cheque_print.action_cheque_format')
            raise RedirectWarning(
                _("No cheque format is configured for journal %s. "
                  "Create a cheque format first.", self[:1].journal_id.display_name),
                action.id, _("Configure Cheque Formats"))
        # Cheques do not use the company document layout: skip its configurator.
        action = super(AccountPayment, self.with_context(discard_logo_check=True)).do_print_checks()
        self._log_printed_cheque()
        return action

    def _log_printed_cheque(self):
        """Keep a copy of each printed cheque (PDF) in the payment's chatter."""
        for payment in self:
            pdf, _type = self.env['ir.actions.report']._render_qweb_pdf(CHEQUE_LAYOUT, payment.ids)
            number = payment.check_number or ''
            amount = formatLang(self.env, payment.amount, currency_obj=payment.currency_id)
            payee = payment.partner_id.display_name or ''
            payment.message_post(
                body=Markup(_("Cheque %(number)s printed: %(amount)s to %(payee)s")) % {
                    'number': number, 'amount': amount, 'payee': payee},
                attachments=[(_("Cheque %(number)s - %(payee)s.pdf", number=number, payee=payee), pdf)],
            )
