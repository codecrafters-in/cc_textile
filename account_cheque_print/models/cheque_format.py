import logging
import math
import textwrap
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_round
from odoo.addons.base.models.ir_actions_report import _wkhtml

_logger = logging.getLogger(__name__)

# The distro (unpatched Qt) build of wkhtmltopdf ignores --disable-smart-shrinking
# and renders CSS lengths at ~76.83 % of their size. The patched-Qt build
# recommended by Odoo renders them 1:1.
UNPATCHED_QT_SCALE = 1.3016

try:
    from num2words import num2words
except ImportError:  # pragma: no cover
    num2words = None

DATE_FORMATS = [
    ('%d%m%Y', 'DDMMYYYY (boxed, e.g. CTS-2010)'),
    ('%d/%m/%Y', 'DD/MM/YYYY'),
    ('%d-%m-%Y', 'DD-MM-YYYY'),
    ('%m/%d/%Y', 'MM/DD/YYYY'),
    ('%m%d%Y', 'MMDDYYYY (boxed)'),
    ('%Y-%m-%d', 'YYYY-MM-DD'),
    ('%d %b %Y', 'DD Mon YYYY'),
    ('%B %d, %Y', 'Month DD, YYYY'),
]

PAPER_SIZES = {
    # key: (wkhtmltopdf format, orientation, width mm, height mm)
    'a4': ('A4', 'Portrait', 210, 297),
    'a4_landscape': ('A4', 'Landscape', 297, 210),
    'letter': ('Letter', 'Portrait', 216, 279),
}


def _group_indian(integral):
    """'1234567' -> '12,34,567'"""
    if len(integral) <= 3:
        return integral
    head, tail = integral[:-3], integral[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ','.join(groups + [tail])


def _group_international(integral):
    """'1234567' -> '1,234,567'"""
    return f'{int(integral):,}'


class ChequeFormat(models.Model):
    _name = 'cheque.format'
    _description = 'Cheque Format'
    _order = 'sequence, id'

    # ------------------------------------------------------------------
    # General
    # ------------------------------------------------------------------
    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    bank_id = fields.Many2one('res.bank', string='Bank')
    journal_ids = fields.One2many('account.journal', 'cheque_format_id', string='Journals')

    # ------------------------------------------------------------------
    # Paper / cheque dimensions (all values in mm)
    # ------------------------------------------------------------------
    cheque_width = fields.Float(string='Cheque Width (mm)', default=203.2, required=True)
    cheque_height = fields.Float(string='Cheque Height (mm)', default=93.0, required=True)
    paper_size = fields.Selection([
        ('cheque', 'Cheque size (feed the cheque leaf directly)'),
        ('a4', 'A4 Portrait'),
        ('a4_landscape', 'A4 Landscape'),
        ('letter', 'US Letter Portrait'),
    ], default='cheque', required=True,
        help="Page size sent to the printer. With A4/Letter, use the offsets to "
             "place the cheque where the leaf sits in your printer tray.")
    offset_top = fields.Float(string='Offset Top (mm)',
                              help="Shift the whole cheque down (negative = up). "
                                   "Use this to compensate your printer's feed.")
    offset_left = fields.Float(string='Offset Left (mm)',
                               help="Shift the whole cheque right (negative = left).")
    scale_factor = fields.Float(
        string='Scale Correction', digits=(4, 4), default=0.0,
        help="Multiplier applied to the whole layout so that 1 mm on screen is "
             "1 mm on paper. Leave 0 for automatic detection (1.0 with the "
             "patched-Qt wkhtmltopdf recommended by Odoo, 1.3016 with the "
             "distribution package). If a 100 mm grid line prints as 98 mm, "
             "multiply the current factor by 100/98.")
    scale_factor_effective = fields.Float(
        string='Effective Scale', digits=(4, 4), compute='_compute_scale_factor_effective')

    # ------------------------------------------------------------------
    # Typography
    # ------------------------------------------------------------------
    font_family = fields.Char(default='DejaVu Sans, Arial, sans-serif', required=True)
    font_size = fields.Float(string='Font Size (pt)', default=11.0, required=True)
    uppercase = fields.Boolean(string='Uppercase Text', help="Print payee and amount in words in capitals.")

    # ------------------------------------------------------------------
    # Date
    # ------------------------------------------------------------------
    date_format = fields.Selection(DATE_FORMATS, default='%d%m%Y', required=True)
    date_top = fields.Float(string='Date Top (mm)', default=9.0)
    date_left = fields.Float(string='Date Left (mm)', default=157.0)
    date_char_spacing = fields.Float(
        string='Date Box Width (mm)', default=5.0,
        help="Width of each character box for boxed dates (CTS cheques). "
             "Set 0 to print the date as plain text.")

    # ------------------------------------------------------------------
    # Payee
    # ------------------------------------------------------------------
    payee_top = fields.Float(string='Payee Top (mm)', default=21.0)
    payee_left = fields.Float(string='Payee Left (mm)', default=20.0)
    payee_width = fields.Float(string='Payee Max Width (mm)', default=150.0)
    payee_prefix = fields.Char(help="Optional text printed before the payee name.")
    payee_suffix = fields.Char(help="Optional text printed after the payee name, e.g. '**'.")
    show_bearer_strike = fields.Boolean(
        string="Strike 'or Bearer'",
        help="Draw a line through the pre-printed 'OR BEARER' at the end of the payee "
             "line, so the cheque can only be paid to the named payee.")
    bearer_top = fields.Float(string='Strike Line Top (mm)', default=23.0,
                              help="Vertical position of the strike line (middle of the 'OR BEARER' text).")
    bearer_left = fields.Float(string='Strike Line Left (mm)', default=176.0)
    bearer_width = fields.Float(string='Strike Line Width (mm)', default=22.0)

    # ------------------------------------------------------------------
    # Amount in words
    # ------------------------------------------------------------------
    words_top = fields.Float(string='Words Line 1 Top (mm)', default=30.0)
    words_left = fields.Float(string='Words Line 1 Left (mm)', default=30.0)
    words_line1_chars = fields.Integer(
        string='Words Line 1 Max Characters', default=60,
        help="Amount in words is wrapped onto line 2 after this many characters.")
    words_line2_top = fields.Float(string='Words Line 2 Top (mm)', default=38.0)
    words_line2_left = fields.Float(string='Words Line 2 Left (mm)', default=10.0)
    words_width = fields.Float(string='Words Max Width (mm)', default=140.0)
    words_style = fields.Selection([
        ('indian', 'Indian (Lakh / Crore)'),
        ('international', 'International (Million / Billion)'),
        ('lang', "User's language"),
    ], default='indian', required=True)
    words_currency_position = fields.Selection([
        ('before', 'Before amount (Rupees One Thousand ...)'),
        ('after', 'After amount (One Thousand Rupees ...)'),
        ('none', 'Do not print currency name'),
    ], default='before', required=True)
    words_prefix = fields.Char(help="Text printed before the amount in words.")
    words_suffix = fields.Char(default='Only', help="Text printed after the amount in words, e.g. 'Only'.")

    # ------------------------------------------------------------------
    # Amount in figures
    # ------------------------------------------------------------------
    amount_top = fields.Float(string='Amount Top (mm)', default=37.0)
    amount_left = fields.Float(string='Amount Left (mm)', default=160.0)
    amount_font_size = fields.Float(string='Amount Font Size (pt)', default=12.0)
    amount_bold = fields.Boolean(default=True)
    amount_grouping = fields.Selection([
        ('indian', 'Indian (12,34,567.00)'),
        ('international', 'International (1,234,567.00)'),
        ('none', 'None (1234567.00)'),
    ], default='indian', required=True)
    amount_show_symbol = fields.Boolean(string='Print Currency Symbol')
    amount_prefix = fields.Char(default='**', help="Printed before the figures, e.g. '**' to prevent tampering.")
    amount_suffix = fields.Char(default='/-', help="Printed after the figures, e.g. '/-'.")

    # ------------------------------------------------------------------
    # A/C Payee crossing
    # ------------------------------------------------------------------
    show_ac_payee = fields.Boolean(string='Print A/C Payee Crossing', default=True)
    ac_payee_text = fields.Char(string='Crossing Text', default='A/C PAYEE ONLY')
    ac_payee_top = fields.Float(string='Crossing Top (mm)', default=10.0)
    ac_payee_left = fields.Float(string='Crossing Left (mm)', default=8.0)
    ac_payee_width = fields.Float(string='Crossing Width (mm)', default=38.0)
    ac_payee_angle = fields.Float(string='Crossing Angle (deg)', default=-20.0,
                                  help="Rotation of the crossing. 0 = horizontal, negative = rising.")

    # ------------------------------------------------------------------
    # Optional elements
    # ------------------------------------------------------------------
    show_cheque_number = fields.Boolean(string='Print Cheque Number',
                                        help="Only needed when your cheque leaves are not pre-numbered.")
    cheque_number_top = fields.Float(string='Cheque No. Top (mm)', default=80.0)
    cheque_number_left = fields.Float(string='Cheque No. Left (mm)', default=10.0)

    show_memo = fields.Boolean(string='Print Memo')
    memo_top = fields.Float(string='Memo Top (mm)', default=55.0)
    memo_left = fields.Float(string='Memo Left (mm)', default=10.0)

    show_company = fields.Boolean(string='Print Company Name (signature)',
                                  help="Prints 'For <Company>' above the signature area.")
    company_prefix = fields.Char(default='For ')
    company_top = fields.Float(string='Company Top (mm)', default=58.0)
    company_left = fields.Float(string='Company Left (mm)', default=140.0)

    # ------------------------------------------------------------------
    # Test print helpers
    # ------------------------------------------------------------------
    background_image = fields.Image(
        string='Blank Cheque Scan', max_width=2400, max_height=1200,
        help="Scan of a blank cheque (at the exact cheque size). Printed only "
             "on test prints to check the alignment.")
    test_show_background = fields.Boolean(string='Show Scan on Test Print', default=True)
    test_show_grid = fields.Boolean(string='Show mm Grid on Test Print', default=True)
    test_show_border = fields.Boolean(string='Show Cheque Border on Test Print', default=True)

    # ------------------------------------------------------------------
    # Constraints
    # ------------------------------------------------------------------
    @api.constrains('cheque_width', 'cheque_height', 'font_size', 'amount_font_size', 'words_line1_chars')
    def _check_dimensions(self):
        for fmt in self:
            if fmt.cheque_width <= 0 or fmt.cheque_height <= 0:
                raise ValidationError(_("Cheque width and height must be positive."))
            if fmt.font_size <= 0 or fmt.amount_font_size <= 0:
                raise ValidationError(_("Font sizes must be positive."))
            if fmt.words_line1_chars <= 0:
                raise ValidationError(_("Words line 1 max characters must be positive."))

    @api.depends('scale_factor')
    def _compute_scale_factor_effective(self):
        auto = self._get_auto_scale()
        for fmt in self:
            fmt.scale_factor_effective = fmt.scale_factor or auto

    @api.model
    def _get_auto_scale(self):
        info = _wkhtml()
        if info.state == 'ok' and not info.is_patched_qt:
            return UNPATCHED_QT_SCALE
        return 1.0

    # ------------------------------------------------------------------
    # Paper format
    # ------------------------------------------------------------------
    def _get_paperformat(self):
        """Virtual (non-stored) paper format matching this cheque format.

        DPI 96 + disabled smart shrinking makes 1 CSS mm == 1 printed mm.
        """
        self.ensure_one()
        vals = {
            'name': self.name,
            'margin_top': 0, 'margin_bottom': 0, 'margin_left': 0, 'margin_right': 0,
            'header_line': False,
            'header_spacing': 0,
            'disable_shrinking': True,
            'dpi': 96,
        }
        if self.paper_size == 'cheque':
            vals.update({
                'format': 'custom',
                'orientation': 'Portrait',
                'page_width': math.ceil(self.cheque_width + max(self.offset_left, 0)),
                'page_height': math.ceil(self.cheque_height + max(self.offset_top, 0)),
            })
        else:
            paper, orientation, _w, _h = PAPER_SIZES[self.paper_size]
            vals.update({'format': paper, 'orientation': orientation})
        return self.env['report.paperformat'].new(vals)

    def _get_page_size(self):
        """(width, height) of the printed page in mm."""
        self.ensure_one()
        if self.paper_size == 'cheque':
            fmt = self._get_paperformat()
            return fmt.page_width, fmt.page_height
        return PAPER_SIZES[self.paper_size][2:]

    # ------------------------------------------------------------------
    # Value helpers
    # ------------------------------------------------------------------
    def _case(self, text):
        return (text or '').upper() if self.uppercase else (text or '')

    def _num_to_words(self, number):
        if num2words is None:
            _logger.warning("The python library 'num2words' is missing, cannot print amounts in words.")
            return str(number)
        if self.words_style == 'indian':
            lang = 'en_IN'
        elif self.words_style == 'international':
            lang = 'en'
        else:
            lang = self.env['res.lang']._get_data(code=self.env.lang or 'en_US').iso_code or 'en'
        try:
            words = num2words(number, lang=lang)
        except NotImplementedError:
            words = num2words(number, lang='en')
        words = words.replace(',', '')
        if self.words_style == 'indian':
            # Indian cheque style: "twelve lakh, thirty-four thousand, five hundred
            # and sixty-seven" -> "Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven".
            # Keeps a single "And" (before the paise) on the cheque.
            words = ' '.join(w for w in words.replace('-', ' ').split() if w != 'and')
        # "one hundred and twenty-three" -> "One Hundred And Twenty-Three"
        return words.title()

    def _amount_to_words(self, amount, currency):
        self.ensure_one()
        amount = float_round(abs(amount), precision_digits=currency.decimal_places)
        integral, _sep, fractional = f'{amount:.{currency.decimal_places}f}'.partition('.')
        int_words = self._num_to_words(int(integral))
        frac_value = int(fractional or 0)
        unit = currency.currency_unit_label or ''
        subunit = currency.currency_subunit_label or ''
        if self.words_currency_position == 'before':
            text = f'{unit} {int_words}'.strip()
            if frac_value:
                text += f' And {self._num_to_words(frac_value)} {subunit}'.rstrip()
        elif self.words_currency_position == 'after':
            text = f'{int_words} {unit}'.strip()
            if frac_value:
                text += f' And {self._num_to_words(frac_value)} {subunit}'.rstrip()
        else:
            text = int_words
            if frac_value:
                text += f' And {fractional}/{10 ** currency.decimal_places}'
        parts = [self.words_prefix, text, self.words_suffix]
        return self._case(' '.join(p.strip() for p in parts if p and p.strip()))

    def _split_words(self, words):
        """Split the amount in words over the two lines of the cheque."""
        self.ensure_one()
        lines = textwrap.wrap(words, width=self.words_line1_chars, break_long_words=False) or ['']
        return lines[0], ' '.join(lines[1:])

    def _format_amount(self, amount, currency):
        self.ensure_one()
        amount = float_round(abs(amount), precision_digits=currency.decimal_places)
        integral, _sep, fractional = f'{amount:.{currency.decimal_places}f}'.partition('.')
        if self.amount_grouping == 'indian':
            integral = _group_indian(integral)
        elif self.amount_grouping == 'international':
            integral = _group_international(integral)
        number = integral + (f'.{fractional}' if fractional else '')
        if self.amount_show_symbol:
            number = f'{currency.symbol}{number}' if currency.position == 'before' else f'{number} {currency.symbol}'
        return f'{self.amount_prefix or ""}{number}{self.amount_suffix or ""}'

    def _format_date(self, value):
        self.ensure_one()
        return value.strftime(self.date_format) if value else ''

    def _build_values(self, *, date_value, payee, amount, currency, cheque_number, memo, company):
        self.ensure_one()
        words_line1, words_line2 = self._split_words(self._amount_to_words(amount, currency))
        date_str = self._format_date(date_value)
        payee_parts = [self.payee_prefix, payee, self.payee_suffix]
        return {
            'date': date_str,
            'date_chars': list(date_str) if self.date_char_spacing > 0 else [],
            'payee': self._case(' '.join(p.strip() for p in payee_parts if p and p.strip())),
            'words_line1': words_line1,
            'words_line2': words_line2,
            'amount': self._format_amount(amount, currency),
            'cheque_number': cheque_number or '',
            'memo': memo or '',
            'company': f'{self.company_prefix or ""}{company.name}' if company else '',
        }

    def _prepare_cheque_values(self, payment):
        """Values printed on the cheque for an account.payment."""
        self.ensure_one()
        return self._build_values(
            date_value=payment.date,
            payee=payment.partner_id.commercial_partner_id.name or payment.partner_id.name or '',
            amount=payment.amount,
            currency=payment.currency_id,
            cheque_number=payment.check_number,
            memo=payment.memo,
            company=payment.company_id,
        )

    def _prepare_sample_values(self):
        self.ensure_one()
        currency = self.company_id.currency_id or self.env.company.currency_id
        return self._build_values(
            date_value=fields.Date.context_today(self) or date.today(),
            payee='Sample Supplier Private Limited',
            amount=1234567.89,
            currency=currency,
            cheque_number='000123',
            memo='INV/2026/00042',
            company=self.company_id,
        )

    def _get_grid_lines(self):
        """Positions (mm) of the calibration grid lines, every 10 mm."""
        self.ensure_one()
        return (list(range(10, int(self.cheque_width) + 1, 10)),
                list(range(10, int(self.cheque_height) + 1, 10)))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_print_test(self):
        self.ensure_one()
        return self.env.ref('account_cheque_print.action_report_cheque_test').report_action(self, config=False)
