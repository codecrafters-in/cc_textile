from odoo import api, models


class ReportCheque(models.AbstractModel):
    _name = 'report.account_cheque_print.report_cheque'
    _description = 'Cheque Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        payments = self.env['account.payment'].browse(docids)
        fmt = payments._get_cheque_format()
        return {
            'doc_ids': docids,
            'doc_model': 'account.payment',
            'docs': payments,
            'fmt': fmt,
            'cheques': [dict(fmt._prepare_cheque_values(payment), record=payment) for payment in payments] if fmt else [],
            'test_mode': False,
        }


class ReportChequeTest(models.AbstractModel):
    _name = 'report.account_cheque_print.report_cheque_test'
    _description = 'Cheque Test Print'

    @api.model
    def _get_report_values(self, docids, data=None):
        fmt = self.env['cheque.format'].browse(docids)[:1]
        return {
            'doc_ids': docids,
            'doc_model': 'cheque.format',
            'docs': fmt,
            'fmt': fmt,
            'cheques': [dict(fmt._prepare_sample_values(), record=fmt)],
            'test_mode': True,
        }
