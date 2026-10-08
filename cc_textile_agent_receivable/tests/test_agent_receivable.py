import io
import zipfile
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.cc_textile_agent_receivable.models.agent_receivable_report import AGENT_PATH


@tagged("post_install", "-at_install", "cc_textile_agent_receivable")
class TestAgentReceivable(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for xmlid in ("cc_textile_agent_commission.group_agent_commission_enabled",
                      "cc_textile_small_bills.group_small_bills_enabled"):
            cls.env.ref(xmlid).write({"user_ids": [Command.link(cls.env.user.id)]})
        cls.env.registry.clear_cache("groups")

        Partner = cls.env["res.partner"]
        cls.agent_a = cls.env["cc.textile.agent"].create({"partner_id": Partner.create({"name": "ZZ Agent Alpha"}).id})
        cls.agent_b = cls.env["cc.textile.agent"].create({"partner_id": Partner.create({"name": "ZZ Agent Beta"}).id})
        cls.a1 = Partner.create({"name": "ZZ Alpha One", "cc_textile_agent_id": cls.agent_a.id})
        cls.a2 = Partner.create({"name": "ZZ Alpha Two", "is_company": True, "cc_textile_agent_id": cls.agent_a.id})
        cls.a2_contact = Partner.create({"name": "ZZ Alpha Two Buyer", "parent_id": cls.a2.id})
        cls.b1 = Partner.create({"name": "ZZ Beta One", "cc_textile_agent_id": cls.agent_b.id})
        cls.n1 = Partner.create({"name": "ZZ Nobody"})
        cls.product = cls.env["product.product"].create({
            "name": "ZZ Receivable Product", "sale_ok": True, "type": "service",
            "invoice_policy": "order", "taxes_id": [Command.clear()],
        })

        cls.report = cls.env.ref("cc_textile_agent_receivable.agent_receivable_report")
        cls.original = cls.env.ref("cc_textile_small_bills.small_bill_receivable_report")

    def _invoice(self, partner, amount):
        move = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": partner.id,
            "invoice_date": fields.Date.context_today(self.env.user),
            "invoice_line_ids": [Command.create({
                "product_id": self.product.id, "quantity": 1, "price_unit": amount, "tax_ids": [Command.clear()],
            })],
        })
        move.action_post()
        return move

    def _cash_bill(self, partner, price):
        order = self.env["sale.order"].create({
            "partner_id": partner.id,
            "cc_textile_full_cash": True,
            "order_line": [Command.create({
                "product_id": self.product.id, "product_uom_qty": 1, "price_unit": price, "tax_ids": [Command.clear()],
            })],
        })
        order.action_confirm()
        action = order.action_cc_textile_create_cash_bill()
        self.env[action["res_model"]].with_context(action.get("context", {})).create({"lr_no": "LR-1"}).action_confirm()
        return order._cc_textile_standalone_small_invoices()

    def _options(self, report, **extra):
        return report.get_options({
            "date": {
                "date_from": False,
                "date_to": fields.Date.to_string(fields.Date.context_today(self.env.user)),
                "filter": "custom",
                "mode": "single",
            },
            **extra,
        })

    def _setup_bills(self):
        self._invoice(self.a1, 1000.0)
        self._cash_bill(self.a1, 400.0)
        self._invoice(self.a2_contact, 500.0)
        self._invoice(self.b1, 700.0)
        self._invoice(self.n1, 300.0)
        # The report screen flushes before computing; these tests call the query directly.
        self.env.flush_all()

    @staticmethod
    def _total_due(line):
        return next(col["no_format"] for col in line["columns"] if col["expression_label"] == "total_due")

    def test_agent_totals_match_original_report(self):
        self._setup_bills()
        # Partner filter keeps the test independent of other data in the database.
        ours_only = {"partner_ids": (self.a1 | self.a2 | self.b1 | self.n1).ids}
        options = self._options(self.report, **ours_only)
        handler = self.env[self.report.custom_handler_model_name]
        by_agent = dict(handler._small_bill_receivable_engine_common(options, "cc_agent_id", "partner_id,move_id"))
        ours = {
            key: by_agent[key]["total_due"]
            for key in (self.agent_a.id, self.agent_b.id, None)
        }
        self.assertEqual(ours, {self.agent_a.id: 1900.0, self.agent_b.id: 700.0, None: 300.0})
        self.assertEqual(by_agent[self.agent_a.id]["small_bill_due"], 400.0)

        original_options = self._options(self.original, **ours_only)
        original_handler = self.env[self.original.custom_handler_model_name]
        original_total = sum(r["total_due"] for r in original_handler._get_small_bill_receivable_rows(
            self.original, original_options, "partner_id"))
        self.assertAlmostEqual(sum(values["total_due"] for values in by_agent.values()), original_total)
        self.assertNotEqual(original_handler._name, handler._name, "the original report keeps its own handler")

    def test_agent_filter_applies_to_invoices_and_small_bills(self):
        self._setup_bills()
        handler = self.env[self.report.custom_handler_model_name]
        options = self._options(self.report)

        def partners(agent_value):
            rows = handler._get_small_bill_receivable_rows(
                self.report, {**options, "forced_domain": [(AGENT_PATH, "=", agent_value)]}, "partner_id")
            return {row["grouping_key"]: row for row in rows}

        alpha = partners(self.agent_a.id)
        # The buyer's invoice is booked on the company, so it shows under ZZ Alpha Two.
        self.assertEqual(set(alpha), {self.a1.id, self.a2.id})
        self.assertEqual(alpha[self.a1.id]["small_bill_due"], 400.0)
        self.assertEqual(set(partners(self.agent_b.id)), {self.b1.id})
        nobody = partners(False)
        self.assertIn(self.n1.id, nobody)
        self.assertFalse({self.a1.id, self.a2.id, self.b1.id} & set(nobody))

    def test_unfolded_lines_and_exports(self):
        self._setup_bills()
        options = self._options(self.report, unfold_all=True)
        lines = self.report._get_lines(options)
        names = [line["name"] for line in lines]
        for name in ("ZZ Agent Alpha", "ZZ Agent Beta", "No agent", "ZZ Alpha One", "ZZ Beta One", "ZZ Nobody"):
            self.assertIn(name, names)

        alpha = names.index("ZZ Agent Alpha")
        beta = names.index("ZZ Agent Beta")
        self.assertLess(alpha, names.index("ZZ Alpha One"))
        self.assertLess(names.index("ZZ Alpha One"), beta, "Alpha's customers sit under Alpha")
        self.assertLess(beta, names.index("ZZ Beta One"))
        self.assertGreater(lines[names.index("ZZ Alpha One")]["level"], lines[alpha]["level"])
        self.assertEqual(self._total_due(lines[beta]), 700.0)

        xlsx = self.report.export_to_xlsx(options)["file_content"]
        with zipfile.ZipFile(io.BytesIO(xlsx)) as book:
            text = "".join(book.read(name).decode() for name in book.namelist() if name.endswith(".xml"))
        for name in ("ZZ Agent Alpha", "ZZ Beta One", "No agent"):
            self.assertIn(name, text)

        bodies = []

        def fake_pdf(_self, bodies_html, *args, **kwargs):
            bodies.extend(bodies_html)
            return b"%PDF-1.4 test"

        with patch.object(type(self.env["ir.actions.report"]), "_run_wkhtmltopdf", fake_pdf):
            pdf = self.report.export_to_pdf(options)
        self.assertEqual(pdf["file_type"], "pdf")
        html = "".join(str(body) for body in bodies)
        for name in ("ZZ Agent Alpha", "ZZ Beta One", "No agent"):
            self.assertIn(name, html)

    def test_menu_needs_agent_access_under_ch_reports(self):
        menu = self.env.ref("cc_textile_agent_receivable.menu_agent_receivable_report")
        self.assertEqual(menu.parent_id, self.env.ref("cc_textile_small_bills.menu_cc_textile_ch_reports"))
        self.assertEqual(menu.group_ids, self.env.ref("cc_textile_agent_commission.group_agent_commission_enabled"))
