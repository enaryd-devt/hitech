from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestPrimetechFundTransfer(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Transfer = cls.env["primetech.fund.transfer"]
        cls.cash = cls.company_data["default_journal_cash"]
        cls.bank = cls.company_data["default_journal_bank"]
        cls.wallet = cls.env["account.journal"].create({
            "name": "OM test", "code": "OMT", "type": "cash", "company_id": cls.env.company.id,
        })
        # Put 100 000 in the cash desk.
        misc = cls.company_data["default_journal_misc"]
        opening = cls.env["account.move"].create({
            "move_type": "entry", "journal_id": misc.id, "date": fields.Date.today() - timedelta(days=60),
            "line_ids": [
                (0, 0, {"account_id": cls.cash.default_account_id.id, "debit": 100000.0, "credit": 0.0, "name": "Ouverture"}),
                (0, 0, {"account_id": cls.company_data["default_account_revenue"].id, "debit": 0.0, "credit": 100000.0, "name": "Ouverture"}),
            ],
        })
        opening.action_post()

    def _balance(self, journal):
        return self.Transfer._get_journal_balance(journal)

    def _transfer(self, source, destination, amount, **extra):
        return self.Transfer.create(dict(
            journal_from_id=source.id, journal_to_id=destination.id, amount=amount, memo="Test", **extra
        ))

    def test_post_creates_balanced_posted_entry(self):
        before_cash, before_wallet = self._balance(self.cash), self._balance(self.wallet)
        transfer = self._transfer(self.cash, self.wallet, 30000.0)
        self.assertTrue(transfer.name.startswith("TRF/"))
        transfer.action_post()
        move = transfer.move_id
        self.assertEqual(transfer.state, "posted")
        self.assertEqual(move.state, "posted")
        self.assertEqual(move.journal_id, self.cash)
        debit = move.line_ids.filtered(lambda l: l.debit)
        credit = move.line_ids.filtered(lambda l: l.credit)
        self.assertEqual(debit.account_id, self.wallet.default_account_id)
        self.assertEqual(credit.account_id, self.cash.default_account_id)
        self.assertAlmostEqual(debit.debit, 30000.0)
        self.assertAlmostEqual(credit.credit, 30000.0)
        self.assertAlmostEqual(self._balance(self.cash), before_cash - 30000.0)
        self.assertAlmostEqual(self._balance(self.wallet), before_wallet + 30000.0)
        with self.assertRaises(UserError):
            transfer.amount = 1.0

    def test_cash_cannot_go_negative_but_bank_can(self):
        transfer = self._transfer(self.wallet, self.cash, 5000.0)
        self.assertTrue(transfer.insufficient_funds)
        with self.assertRaises(UserError):
            transfer.action_post()
        self.assertEqual(transfer.state, "draft")
        overdraft = self._transfer(self.bank, self.cash, 5000.0)
        overdraft.action_post()
        self.assertEqual(overdraft.state, "posted")

    def test_cancel_restores_balances(self):
        before_cash, before_wallet = self._balance(self.cash), self._balance(self.wallet)
        transfer = self._transfer(self.cash, self.wallet, 10000.0)
        transfer.action_post()
        move = transfer.move_id
        transfer.action_cancel()
        self.assertEqual(transfer.state, "cancel")
        self.assertEqual(move.state, "cancel")
        self.assertAlmostEqual(self._balance(self.cash), before_cash)
        self.assertAlmostEqual(self._balance(self.wallet), before_wallet)
        transfer.action_draft()
        self.assertEqual(transfer.state, "draft")
        self.assertFalse(transfer.move_id)

    def test_balance_is_checked_at_transfer_date(self):
        # The cash desk was funded 60 days ago: nothing was available before.
        early = self._transfer(self.cash, self.wallet, 1000.0, date=fields.Date.today() - timedelta(days=90))
        with self.assertRaises(UserError):
            early.action_post()

    def test_invalid_transfers(self):
        with self.assertRaises(ValidationError):
            self._transfer(self.cash, self.cash, 100.0)
        with self.assertRaises(Exception):
            with self.env.cr.savepoint():
                self._transfer(self.cash, self.wallet, -5.0)

    def test_access_follows_accounting_menu(self):
        transfer = self._transfer(self.cash, self.wallet, 1000.0)

        def user(login, *groups):
            return self.env["res.users"].create({
                "name": login, "login": login,
                "company_id": self.env.company.id, "company_ids": [Command.set(self.env.company.ids)],
                "groups_id": [Command.set([self.env.ref("base.group_user").id] + [self.env.ref(g).id for g in groups])],
            })

        billing = user("ft_billing", "account.group_account_invoice")
        readonly = user("ft_readonly", "account.group_account_invoice", "account.group_account_readonly")
        accountant = user("ft_accountant", "account.group_account_user")
        menu = self.env.ref("primetech_fund_transfer.menu_primetech_fund_transfer_root")
        accounting_menu = self.env.ref("account.menu_finance_entries")
        for login_user, allowed in ((billing, False), (readonly, True), (accountant, True)):
            visible = self.env["ir.ui.menu"].with_user(login_user)._visible_menu_ids()
            self.assertEqual(menu.id in visible, allowed, login_user.login)
            self.assertEqual(menu.id in visible, accounting_menu.id in visible, login_user.login)
        with self.assertRaises(AccessError):
            transfer.with_user(billing).read(["name"])
        transfer.with_user(readonly).read(["name"])
        with self.assertRaises(AccessError):
            self._transfer(self.cash, self.wallet, 10.0).with_user(readonly).write({"memo": "x"})
        other = self.Transfer.with_user(accountant).create({
            "journal_from_id": self.cash.id, "journal_to_id": self.wallet.id, "amount": 500.0,
        })
        other.action_post()
        self.assertEqual(other.state, "posted")

    def test_period_report_respects_filters(self):
        today = fields.Date.today()
        inside = self._transfer(self.cash, self.wallet, 1000.0, date=today)
        inside.action_post()
        outside = self._transfer(self.cash, self.wallet, 2000.0, date=today - timedelta(days=40))
        outside.action_post()
        wizard = self.env["primetech.fund.transfer.report.wizard"].create({
            "date_from": today - timedelta(days=5), "date_to": today,
        })
        self.assertIn(inside, wizard._get_transfers())
        self.assertNotIn(outside, wizard._get_transfers())
        summary = {row["journal"]: row for row in wizard._get_journal_summary(wizard._get_transfers())}
        self.assertAlmostEqual(summary[self.wallet]["incoming"], 1000.0)
        html = self.env["ir.actions.report"]._render_qweb_html(
            "primetech_fund_transfer.report_fund_transfer_period", wizard.ids)[0].decode()
        self.assertIn(inside.name, html)
        self.assertNotIn(outside.name, html)
        order = self.env["ir.actions.report"]._render_qweb_html(
            "primetech_fund_transfer.report_fund_transfer_order", inside.ids)[0].decode()
        self.assertIn(inside.name, order)
