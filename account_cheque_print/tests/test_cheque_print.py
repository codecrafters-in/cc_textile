from odoo.tests import tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestChequePrint(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.inr = cls.env.ref('base.INR')
        cls.inr.active = True
        cls.fmt = cls.env['cheque.format'].create({
            'name': 'Test CTS',
            'company_id': cls.company_data['company'].id,
        })
        cls.bank_journal = cls.company_data['default_journal_bank']
        cls.bank_journal.cheque_format_id = cls.fmt
        cls.company_data['company'].account_check_printing_layout = 'account_cheque_print.action_report_cheque'
        cls.check_method_line = cls.bank_journal.outbound_payment_method_line_ids.filtered(
            lambda l: l.code == 'check_printing')

    def test_amount_in_figures(self):
        self.assertEqual(self.fmt._format_amount(1234567.891, self.inr), '**12,34,567.89/-')
        self.fmt.amount_grouping = 'international'
        self.assertEqual(self.fmt._format_amount(1234567, self.inr), '**1,234,567.00/-')
        self.fmt.write({'amount_grouping': 'none', 'amount_prefix': False, 'amount_suffix': False})
        self.assertEqual(self.fmt._format_amount(999.5, self.inr), '999.50')

    def test_amount_in_words_indian(self):
        words = self.fmt._amount_to_words(1234567.50, self.inr)
        self.assertTrue(words.startswith(self.inr.currency_unit_label + ' Twelve Lakh'), words)
        self.assertIn('And Fifty ' + self.inr.currency_subunit_label, words)
        self.assertTrue(words.endswith('Only'))
        # Indian cheque style: no hyphens and a single "And" (before the paise).
        self.assertIn('Thirty Four Thousand Five Hundred Sixty Seven And', words)
        self.assertNotIn('-', words)
        self.assertEqual(words.count(' And '), 1, words)

    def test_bearer_strike(self):
        self.fmt.show_bearer_strike = True
        html = self.env['ir.actions.report']._render_qweb_html(
            'account_cheque_print.action_report_cheque_test', self.fmt.ids)[0].decode()
        self.assertIn('border-top: 0.4mm solid #000', html)

    def test_amount_in_words_international_after(self):
        self.fmt.write({'words_style': 'international', 'words_currency_position': 'after',
                        'words_suffix': False, 'uppercase': True})
        words = self.fmt._amount_to_words(1000000, self.inr)
        self.assertEqual(words, ('One Million ' + self.inr.currency_unit_label).upper())

    def test_words_split(self):
        self.fmt.words_line1_chars = 20
        line1, line2 = self.fmt._split_words('Rupees Twelve Lakh Thirty-Four Thousand Only')
        self.assertLessEqual(len(line1), 20)
        self.assertEqual(f'{line1} {line2}', 'Rupees Twelve Lakh Thirty-Four Thousand Only')

    def test_date_boxes(self):
        vals = self.fmt._prepare_sample_values()
        self.assertEqual(len(vals['date_chars']), 8)

    def test_paperformat(self):
        pf = self.fmt._get_paperformat()
        self.assertEqual((pf.format, pf.page_width, pf.page_height, pf.dpi), ('custom', 204, 93, 96))
        report = self.env.ref('account_cheque_print.action_report_cheque')
        self.assertEqual(report.with_context(cheque_format_id=self.fmt.id).get_paperformat().page_width, 204)

    def test_print_payment(self):
        payment = self.env['account.payment'].create({
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': self.partner_a.id,
            'amount': 25000,
            'journal_id': self.bank_journal.id,
            'payment_method_line_id': self.check_method_line.id,
        })
        payment.action_post()
        self.assertTrue(payment.check_layout_available)
        action = payment.print_checks()
        if action.get('res_model') == 'print.prenumbered.checks':
            wizard = self.env['print.prenumbered.checks'].with_context(action['context']).create(
                {'next_check_number': '000100'})
            action = wizard.print_checks()
        self.assertEqual(action['report_name'], 'account_cheque_print.report_cheque')
        self.assertTrue(payment.is_sent)
        # A copy of the printed cheque is kept in the chatter.
        msg = payment.message_ids.filtered(lambda m: 'printed' in (m.body or '') and m.attachment_ids)[:1]
        self.assertTrue(msg, "Printed cheque not logged in the chatter")
        self.assertIn(payment.check_number, msg.body)
        self.assertIn(payment.check_number, msg.attachment_ids.name)
        html = self.env['ir.actions.report']._render_qweb_html(
            'account_cheque_print.action_report_cheque', payment.ids)[0].decode()
        self.assertIn(self.partner_a.name.upper() if self.fmt.uppercase else self.partner_a.name, html)
        self.assertIn('A/C PAYEE ONLY', html)
        self.assertIn('25,000', html)

    def test_test_print(self):
        action = self.fmt.action_print_test()
        self.assertEqual(action['report_name'], 'account_cheque_print.report_cheque_test')
        html = self.env['ir.actions.report']._render_qweb_html(
            'account_cheque_print.action_report_cheque_test', self.fmt.ids)[0].decode()
        self.assertIn('Sample Supplier', html)
