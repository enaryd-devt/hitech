from datetime import date

from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestPartnerSituation(AccountTestInvoicingCommon):

    def _invoice(self, invoice_date, amount):
        invoice = self.env["account.move"].create({
            "move_type": "out_receipt", "partner_id": self.partner_a.id, "invoice_date": invoice_date,
            "date": invoice_date,
            "invoice_line_ids": [(0, 0, {"name": "Prestation", "quantity": 1, "price_unit": amount,
                                         "account_id": self.company_data["default_account_revenue"].id,
                                         "tax_ids": [(6, 0, [])]})],
        })
        invoice.action_post()
        return invoice

    def test_situation_with_opening_balance_and_operations(self):
        self._invoice(date(2026, 9, 10), 400.0)          # before the period: opening balance
        invoice = self._invoice(date(2026, 10, 5), 1000.0)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids).create(
            {"payment_date": date(2026, 10, 20), "amount": 600.0})._create_payments()
        wizard = self.env["primetech.partner.situation.wizard"].create({
            "date_from": date(2026, 10, 1), "date_to": date(2026, 10, 31), "partner_type": "customer"})
        data = wizard._data()
        line = next(item for item in data["lines"] if item["partner"] == self.partner_a.display_name)
        self.assertAlmostEqual(line["opening_balance"], 400.0)
        self.assertAlmostEqual(line["debit"], 1000.0)
        self.assertAlmostEqual(line["credit"], 600.0)
        self.assertAlmostEqual(line["balance"], 800.0)
        kinds = [transaction["kind"] for transaction in line["transactions"]]
        self.assertEqual(kinds, ["Vente", "Règlement"])
        self.assertAlmostEqual(line["transactions"][-1]["running"], 800.0)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "primetech_partner_situation.partner_situation_report", wizard.ids)[0].decode()
        self.assertIn(self.partner_a.display_name, html)
        self.assertIn(invoice.name, html)

    def test_supplier_filter_excludes_customers(self):
        self._invoice(date(2026, 10, 5), 1000.0)
        wizard = self.env["primetech.partner.situation.wizard"].create({
            "date_from": date(2026, 10, 1), "date_to": date(2026, 10, 31), "partner_type": "supplier"})
        self.assertFalse([item for item in wizard._data()["lines"] if item["partner"] == self.partner_a.display_name])
