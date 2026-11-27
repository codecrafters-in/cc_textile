from odoo import models

CHEQUE_REPORTS = (
    'account_cheque_print.report_cheque',
    'account_cheque_print.report_cheque_test',
)


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        report = self._get_report(report_ref)
        if report.report_name in CHEQUE_REPORTS and not self.env.context.get('cheque_format_id'):
            if report.report_name == 'account_cheque_print.report_cheque_test':
                fmt = self.env['cheque.format'].browse(res_ids or [])[:1]
            else:
                fmt = self.env['account.payment'].browse(res_ids or [])._get_cheque_format()
            if fmt:
                self = self.with_context(cheque_format_id=fmt.id)
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)

    def get_paperformat(self):
        fmt_id = self.env.context.get('cheque_format_id')
        if fmt_id and self.report_name in CHEQUE_REPORTS:
            return self.env['cheque.format'].browse(fmt_id)._get_paperformat()
        return super().get_paperformat()
