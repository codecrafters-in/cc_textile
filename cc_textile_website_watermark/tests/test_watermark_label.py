from odoo.tests import TransactionCase, tagged

from odoo.addons.cc_textile_website_watermark.models.watermark_label import (
    cc_textile_design_code,
    cc_textile_watermark_labels,
)


@tagged("post_install", "-at_install")
class TestWatermarkLabel(TransactionCase):

    def test_design_code_picks_the_number_from_the_name(self):
        self.assertEqual(cc_textile_design_code("Design 3123, XXl COLORS"), "3123")

    def test_design_code_keeps_a_code_prefix(self):
        self.assertEqual(
            cc_textile_design_code("Design V-1533 — M, L, XL, XXL — RANI"),
            "V-1533",
        )

    def test_design_code_prefers_a_long_digit_run_over_a_size_word(self):
        # "3PC" describes the garment; "4521" is the design.
        self.assertEqual(cc_textile_design_code("LADIES 3PC SUIT 4521"), "4521")

    def test_design_code_is_empty_without_digits(self):
        self.assertEqual(cc_textile_design_code("Cotton Saree Red"), "")

    def test_labels_shorten_to_partner_and_design(self):
        text, short = cc_textile_watermark_labels(42, "Design 3123, XXl COLORS")

        self.assertEqual(text, "#42-3123")
        self.assertEqual(short, "#42")

    def test_labels_fall_back_to_the_whole_name(self):
        text, short = cc_textile_watermark_labels(42, "Cotton Saree Red")

        self.assertEqual(text, "#42 · Cotton Saree Red")
        self.assertEqual(short, "#42")

    def test_labels_are_partner_only_without_a_name(self):
        self.assertEqual(cc_textile_watermark_labels(42, ""), ("#42", "#42"))
