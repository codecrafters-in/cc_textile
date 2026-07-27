from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestDocNumbering(AccountTestInvoicingCommon):
    """The branch case: several companies sharing one journal must not share a series."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root_company = cls.company_data["company"]
        # A branch, exactly like Aura Creation: a child company that reuses the
        # parent's chart of accounts and therefore the parent's journals.
        cls.branch_company = cls.env["res.company"].create(
            {"name": "Test Branch", "parent_id": cls.root_company.id}
        )
        cls.env.user.company_ids = [Command.link(cls.branch_company.id)]
        cls.sale_journal = cls.company_data["default_journal_sale"]
        cls.purchase_journal = cls.company_data["default_journal_purchase"]
        cls.partner = cls.env["res.partner"].create({"name": "Numbering Partner"})
        # The branch has no payment term or partner accounting properties of its own,
        # and account.move refuses to build a receivable line without a due date.
        cls.payment_term = cls.env.ref("account.account_payment_term_immediate")
        cls.partner.with_company(cls.branch_company).write(
            {
                "property_account_receivable_id": cls.company_data[
                    "default_account_receivable"
                ].id,
                "property_account_payable_id": cls.company_data["default_account_payable"].id,
            }
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Numbering Product", "type": "consu"}
        )

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _configure(self, company, code, doc_types=None):
        company.sudo().cc_doc_code = code
        return self.env["cc.doc.sequence"]._generate_for_company(company, doc_types=doc_types)

    def _invoice(self, company, move_type="out_invoice", post=True):
        move = (
            self.env["account.move"]
            .with_company(company)
            .create(
                {
                    "move_type": move_type,
                    "partner_id": self.partner.id,
                    "company_id": company.id,
                    "journal_id": self.sale_journal.id
                    if move_type in ("out_invoice", "out_refund")
                    else self.purchase_journal.id,
                    "invoice_date": fields.Date.to_date("2026-06-15"),
                    "invoice_payment_term_id": self.payment_term.id,
                    "date": fields.Date.to_date("2026-06-15"),
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "quantity": 1,
                                "price_unit": 100.0,
                                # Numbering is the subject here; default taxes belong to
                                # the parent's fiscal country and only get in the way.
                                "tax_ids": [Command.clear()],
                            }
                        )
                    ],
                }
            )
        )
        if post:
            move.action_post()
        return move

    def _sale_order(self, company):
        return (
            self.env["sale.order"]
            .sudo()
            .with_company(company)
            .create({"partner_id": self.partner.id, "company_id": company.id})
        )

    def _purchase_order(self, company):
        return (
            self.env["purchase.order"]
            .sudo()
            .with_company(company)
            .create({"partner_id": self.partner.id, "company_id": company.id})
        )

    # ------------------------------------------------------------------
    # tests
    # ------------------------------------------------------------------
    def test_sale_orders_are_numbered_per_company(self):
        self._configure(self.root_company, "RT", ["sale_order"])
        self._configure(self.branch_company, "BR", ["sale_order"])

        self.assertEqual(self._sale_order(self.root_company).name, "RT/SO/0001")
        self.assertEqual(self._sale_order(self.branch_company).name, "BR/SO/0001")
        self.assertEqual(self._sale_order(self.root_company).name, "RT/SO/0002")
        self.assertEqual(self._sale_order(self.branch_company).name, "BR/SO/0002")

    def test_purchase_orders_are_numbered_per_company(self):
        self._configure(self.root_company, "RT", ["purchase_order"])
        self._configure(self.branch_company, "BR", ["purchase_order"])

        self.assertEqual(self._purchase_order(self.root_company).name, "RT/PO/0001")
        self.assertEqual(self._purchase_order(self.branch_company).name, "BR/PO/0001")
        self.assertEqual(self._purchase_order(self.root_company).name, "RT/PO/0002")

    def test_invoices_split_on_a_shared_journal(self):
        """The crux: one journal, two companies, two independent series."""
        self._configure(self.root_company, "RT", ["out_invoice"])
        self._configure(self.branch_company, "BR", ["out_invoice"])

        root_first = self._invoice(self.root_company)
        branch_first = self._invoice(self.branch_company)
        root_second = self._invoice(self.root_company)
        branch_second = self._invoice(self.branch_company)

        # Same journal for all four...
        self.assertEqual(root_first.journal_id, branch_first.journal_id)
        # ...but each company counts on its own.
        self.assertEqual(root_first.name, "RT/INV/0001")
        self.assertEqual(branch_first.name, "BR/INV/0001")
        self.assertEqual(root_second.name, "RT/INV/0002")
        self.assertEqual(branch_second.name, "BR/INV/0002")

    def test_credit_notes_have_their_own_series(self):
        self._configure(self.root_company, "RT", ["out_invoice", "out_refund"])

        self.assertEqual(self._invoice(self.root_company).name, "RT/INV/0001")
        self.assertEqual(self._invoice(self.root_company, "out_refund").name, "RT/CN/0001")
        self.assertEqual(self._invoice(self.root_company).name, "RT/INV/0002")
        self.assertEqual(self._invoice(self.root_company, "out_refund").name, "RT/CN/0002")

    def test_vendor_bills_are_numbered_per_company(self):
        self._configure(self.root_company, "RT", ["in_invoice"])
        self._configure(self.branch_company, "BR", ["in_invoice"])

        self.assertEqual(self._invoice(self.root_company, "in_invoice").name, "RT/BILL/0001")
        self.assertEqual(self._invoice(self.branch_company, "in_invoice").name, "BR/BILL/0001")

    def test_unconfigured_company_keeps_standard_numbering(self):
        move = self._invoice(self.root_company)
        self.assertNotIn("/INV/", move.name)
        self.assertTrue(move.name.startswith(self.sale_journal.code))

    def test_switch_over_leaves_old_numbers_alone(self):
        legacy = self._invoice(self.root_company)
        legacy_name = legacy.name
        self.assertTrue(legacy_name.startswith(self.sale_journal.code))

        self._configure(self.root_company, "RT", ["out_invoice"])
        switched = self._invoice(self.root_company)

        self.assertEqual(switched.name, "RT/INV/0001")
        self.assertEqual(legacy.name, legacy_name, "an already posted move must never be renamed")
        self.assertEqual(self._invoice(self.root_company).name, "RT/INV/0002")

    def test_archiving_restores_standard_numbering(self):
        config = self._configure(self.root_company, "RT", ["out_invoice"])
        config.active = False

        restored = self._invoice(self.root_company)
        self.assertTrue(
            restored.name.startswith(self.sale_journal.code),
            "an archived line must hand numbering back to Odoo, got %s" % restored.name,
        )

    def test_prefix_that_looks_like_a_year_is_rejected(self):
        # AC20/INV/0001 would be read as the year 20 and rewritten every January.
        self.root_company.sudo().cc_doc_code = "RT"
        config = self.env["cc.doc.sequence"]._generate_for_company(
            self.root_company, doc_types=["out_invoice"]
        )
        with self.assertRaises(ValidationError):
            config.prefix = "AC20/INV/"

    def test_prefix_ending_with_a_digit_is_rejected(self):
        self.root_company.sudo().cc_doc_code = "RT"
        config = self.env["cc.doc.sequence"]._generate_for_company(
            self.root_company, doc_types=["out_invoice"]
        )
        with self.assertRaises(ValidationError):
            config.prefix = "RT/INV1"

    def test_two_companies_cannot_share_a_prefix(self):
        self._configure(self.root_company, "RT", ["out_invoice"])
        branch_config = self._configure(self.branch_company, "BR", ["out_invoice"])
        with self.assertRaises(ValidationError):
            branch_config.prefix = "RT/INV/"

    def test_invoice_prefix_longer_than_gst_limit_is_rejected(self):
        self.root_company.sudo().cc_doc_code = "RT"
        config = self.env["cc.doc.sequence"]._generate_for_company(
            self.root_company, doc_types=["out_invoice"]
        )
        with self.assertRaises(ValidationError):
            config.write({"prefix": "VERYLONGBRANCH/INVOICE/", "padding": 6})

    def test_every_sequence_backed_document_is_per_company(self):
        """Covers sale/purchase orders plus every CH document that is installed."""
        self._configure(self.root_company, "RT")
        branch_lines = self._configure(self.branch_company, "BR")
        sequence_model = self.env["ir.sequence"].sudo()

        checked = []
        for line in branch_lines.filtered(lambda config: config.engine == "ir_sequence"):
            code = line._doc_type_info()["seq_code"]
            branch_number = sequence_model.with_company(self.branch_company).next_by_code(code)
            root_number = sequence_model.with_company(self.root_company).next_by_code(code)
            self.assertTrue(
                branch_number.startswith("BR/"), "%s gave %s" % (code, branch_number)
            )
            self.assertTrue(root_number.startswith("RT/"), "%s gave %s" % (code, root_number))
            # Both start at one, so the two companies count independently.
            self.assertTrue(branch_number.endswith("0001"), branch_number)
            self.assertTrue(root_number.endswith("0001"), root_number)
            checked.append(code)

        self.assertIn("sale.order", checked)
        self.assertIn("purchase.order", checked)

    def test_stock_operations_keep_their_own_short_code(self):
        self._configure(self.root_company, "RT", ["stock_picking"])
        picking_types = (
            self.env["stock.picking.type"]
            .sudo()
            .search([("company_id", "=", self.root_company.id)])
            .filtered("sequence_id")
        )
        self.assertTrue(picking_types)
        prefixes = set()
        for picking_type in picking_types:
            prefix = picking_type.sequence_id.prefix
            self.assertTrue(prefix.startswith("RT/"), prefix)
            # Odoo's own OUT / IN / INT / QC tail is what keeps several operation
            # types inside one warehouse apart.
            self.assertTrue(prefix.endswith("%s/" % picking_type.sequence_code), prefix)
            prefixes.add(prefix)
        self.assertEqual(len(prefixes), len(picking_types), "operation prefixes must be unique")

    def test_second_warehouse_gets_its_own_stock_prefix(self):
        self.env["stock.warehouse"].create(
            {"name": "Second WH", "code": "WH2", "company_id": self.root_company.id}
        )
        self._configure(self.root_company, "RT", ["stock_picking"])

        picking_types = (
            self.env["stock.picking.type"]
            .sudo()
            .search([("company_id", "=", self.root_company.id)])
            .filtered("sequence_id")
        )
        prefixes = picking_types.mapped("sequence_id.prefix")
        self.assertEqual(
            len(set(prefixes)), len(prefixes), "each operation type needs a unique prefix"
        )
        self.assertTrue(
            any("WH2" in prefix for prefix in prefixes),
            "the second warehouse must appear in its own prefixes: %s" % prefixes,
        )

    def test_new_company_created_with_a_code_is_ready_immediately(self):
        company = self.env["res.company"].create(
            {"name": "Fresh Branch", "parent_id": self.root_company.id, "cc_doc_code": "FB"}
        )
        lines = self.env["cc.doc.sequence"].search([("company_id", "=", company.id)])
        self.assertTrue(lines, "a company created with a code must be configured at once")
        self.assertEqual(
            lines.filtered(lambda line: line.doc_type == "out_invoice").prefix, "FB/INV/"
        )
        self.assertEqual(self._sale_order(company).name, "FB/SO/0001")

    def test_setup_wizard_suggests_company_initials(self):
        creation = self.env["res.company"].create(
            {"name": "Aura Creation", "parent_id": self.root_company.id}
        )
        collection = self.env["res.company"].create(
            {"name": "Aura Collection", "parent_id": self.root_company.id}
        )
        wizard = self.env["cc.doc.numbering.setup"].create({})
        codes = {line.company_id: line.cc_doc_code for line in wizard.line_ids}

        # Both are built from the name initials...
        self.assertTrue(codes[creation].startswith("AC"), codes[creation])
        self.assertTrue(codes[collection].startswith("AC"), codes[collection])
        # ...and the one processed second grows a letter rather than colliding.
        self.assertNotEqual(codes[creation], codes[collection])
        suggested = [code for code in codes.values() if code]
        self.assertEqual(len(suggested), len(set(suggested)), "suggestions must be unique")

    def test_setup_wizard_survives_a_client_round_trip(self):
        """The web client strips readonly values before saving.

        The wizard hands the browser a line per company; the browser sends them
        straight back on Apply. Anything readonly is dropped on the way, so the
        company must stay writable or the lines arrive without one.
        """
        line_model = self.env["cc.doc.numbering.setup.line"]
        writable = {
            name
            for name, field in line_model._fields.items()
            if not field.readonly and not field.compute
        }
        commands = [
            Command.create({key: value for key, value in command[2].items() if key in writable})
            for command in self.env["cc.doc.numbering.setup"]._default_line_ids()
        ]

        wizard = self.env["cc.doc.numbering.setup"].create({"line_ids": commands})
        self.assertTrue(wizard.line_ids)
        self.assertTrue(
            all(line.company_id for line in wizard.line_ids),
            "every line must keep its company after the round trip",
        )

    def test_setup_wizard_configures_every_company(self):
        wizard = self.env["cc.doc.numbering.setup"].create({})
        by_company = {line.company_id: line for line in wizard.line_ids}
        self.assertIn(self.root_company, by_company)
        self.assertIn(self.branch_company, by_company)
        by_company[self.root_company].cc_doc_code = "RT"
        by_company[self.branch_company].cc_doc_code = "BR"
        wizard.action_apply()

        config = self.env["cc.doc.sequence"].search(
            [("company_id", "in", (self.root_company | self.branch_company).ids)]
        )
        self.assertTrue(config)
        self.assertEqual(
            config.filtered(lambda line: line.doc_type == "out_invoice")
            .filtered(lambda line: line.company_id == self.branch_company)
            .prefix,
            "BR/INV/",
        )
        self.assertEqual(self._invoice(self.branch_company).name, "BR/INV/0001")
