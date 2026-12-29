from datetime import date

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestClubBudget(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.misc = cls.company_data["default_journal_misc"]
        Account = cls.env["account.account"]
        cls.dues = Account.create({"code": "T401", "name": "Player Dues", "account_type": "income"})
        cls.sponsors = Account.create({"code": "T402", "name": "Sponsorship", "account_type": "income_other"})
        cls.field = Account.create({"code": "T613", "name": "Field Rental", "account_type": "expense"})
        cls.kit = Account.create({"code": "T615", "name": "Kit", "account_type": "expense_direct_cost"})
        cls.bank = Account.create({"code": "T100", "name": "Test Bank", "account_type": "asset_cash"})
        cls.budget = cls.env["club.budget"].create({
            "date_from": "2027-01-01",
            "date_to": "2027-12-31",
            "actuals_to": "2027-03-31",
            "line_ids": [
                (0, 0, {"account_id": cls.dues.id, "planned_amount": 14000}),
                (0, 0, {"account_id": cls.field.id, "planned_amount": 5850}),
                (0, 0, {"account_id": cls.kit.id, "planned_amount": 1000}),
            ],
        })

    @classmethod
    def entry(cls, day, account, amount, post=True):
        """Money in when ``amount`` is positive, money out when negative."""
        move = cls.env["account.move"].create({
            "journal_id": cls.misc.id,
            "date": day,
            "line_ids": [
                (0, 0, {"account_id": cls.bank.id, "debit": max(amount, 0), "credit": max(-amount, 0)}),
                (0, 0, {"account_id": account.id, "debit": max(-amount, 0), "credit": max(amount, 0)}),
            ],
        })
        if post:
            move.action_post()
        cls.env.invalidate_all()
        return move

    def line(self, account, budget=None):
        return (budget or self.budget).line_ids.filtered(lambda line: line.account_id == account)

    def test_plan_totals(self):
        self.assertEqual(self.budget.name, "Budget 2027")
        self.assertEqual(self.budget.income_line_ids, self.line(self.dues))
        self.assertEqual(self.budget.expense_line_ids, self.line(self.field) | self.line(self.kit))
        self.assertEqual(self.budget.planned_income, 14000)
        self.assertEqual(self.budget.planned_expense, 6850)
        self.assertEqual(self.budget.planned_result, 7150)
        self.line(self.kit).planned_amount = 2000
        self.assertEqual(self.budget.planned_result, 6150)

    def test_actuals_count_only_posted_entries_in_the_period(self):
        self.entry("2027-01-01", self.dues, 3000)
        self.entry("2027-03-31", self.dues, 500)
        self.entry("2027-02-10", self.dues, -200)  # a refund lowers the income
        self.entry("2027-04-01", self.dues, 999)  # after "Actuals Up To"
        self.entry("2026-12-31", self.dues, 777)  # last year
        self.entry("2025-12-31", self.dues, 555)  # the year before
        self.entry("2027-02-01", self.dues, 111, post=False)
        self.entry("2027-02-01", self.field, -1300)
        dues, field = self.line(self.dues), self.line(self.field)
        self.assertEqual(dues.actual_amount, 3300)
        self.assertEqual(dues.last_year_amount, 777)
        self.assertEqual(dues.remaining_amount, 10700)
        self.assertEqual(field.actual_amount, 1300)
        self.assertAlmostEqual(field.used_share, 1300 / 5850)
        self.assertEqual(self.budget.actual_result, 2000)
        self.budget.actuals_to = "2027-12-31"
        self.assertEqual(dues.actual_amount, 4299)

    def test_actual_matches_the_entries_behind_it(self):
        self.entry("2027-02-01", self.field, -1300)
        self.entry("2027-02-02", self.field, -50)
        self.entry("2027-05-02", self.field, -70)
        line = self.line(self.field)
        entries = self.env["account.move.line"].search(line.action_view_entries()["domain"])
        self.assertEqual(sum(entries.mapped("balance")), line.actual_amount)

    def test_checks(self):
        self.assertAlmostEqual(self.budget.year_share, 90 / 365)
        kit = self.line(self.kit)
        self.assertEqual(kit.check_status, "ok")
        self.entry("2027-02-01", self.kit, -390)  # 39%, under 24.7% + 15 points
        self.assertEqual(kit.check_status, "ok")
        self.entry("2027-02-01", self.kit, -10)  # 40%
        self.assertEqual(kit.check_status, "ahead")
        self.entry("2027-02-01", self.kit, -600)  # exactly the budget
        self.assertEqual(kit.check_status, "ahead")
        self.entry("2027-02-01", self.kit, -0.01)
        self.assertEqual(kit.check_status, "over")
        self.assertFalse(self.line(self.dues).check_status)

    def test_accounts_without_a_line(self):
        self.budget.action_approve()
        self.assertFalse(self.budget.missing_account_ids)
        self.entry("2027-02-01", self.sponsors, 2500)
        self.assertEqual(self.budget.missing_account_ids, self.sponsors)
        self.assertEqual(self.budget.actual_result, 2500)
        # Allowed on an approved budget: the plan itself doesn't change.
        self.budget.action_add_missing_accounts()
        self.assertFalse(self.budget.missing_account_ids)
        self.assertEqual(self.line(self.sponsors).actual_amount, 2500)
        self.assertEqual(self.budget.planned_income, 14000)

    def test_unplanned_cost(self):
        fees = self.env["account.account"].create({"code": "T620", "name": "Fees", "account_type": "expense"})
        self.entry("2027-02-01", fees, -12)
        self.budget.action_add_missing_accounts()
        self.assertEqual(self.line(fees).check_status, "unplanned")

    def test_last_year_accounts(self):
        with self.assertRaises(UserError):
            self.budget.action_add_last_year_accounts()
        self.entry("2026-05-01", self.sponsors, 2500)
        self.entry("2026-05-01", self.dues, 100)
        self.budget.action_add_last_year_accounts()
        added = self.line(self.sponsors)
        self.assertEqual((added.planned_amount, added.last_year_amount), (0, 2500))
        self.assertEqual(len(self.budget.line_ids), 4)

    def test_last_year_period_in_leap_years(self):
        budget = self.env["club.budget"].create({"date_from": "2028-03-01", "date_to": "2029-02-28"})
        self.assertEqual(budget.name, "Budget 2028-2029")
        self.assertEqual(budget._get_last_year_period(), (date(2027, 3, 1), date(2028, 2, 29)))

    def test_approval_locks_the_plan(self):
        self.budget.action_approve()
        self.assertEqual(self.budget.state, "approved")
        self.assertTrue(self.budget.approval_date)
        line = self.line(self.field)
        with self.assertRaises(UserError):
            line.planned_amount = 1
        with self.assertRaises(UserError):
            line.unlink()
        with self.assertRaises(UserError):
            self.budget.date_to = "2027-06-30"
        with self.assertRaises(UserError):
            self.budget.line_ids = [(0, 0, {"account_id": self.sponsors.id, "planned_amount": 5})]
        with self.assertRaises(UserError):
            self.budget.unlink()
        line.explanation = "9 months"

    def test_empty_budget_cannot_be_approved(self):
        budget = self.env["club.budget"].create({"date_from": "2030-01-01", "date_to": "2030-12-31"})
        with self.assertRaises(UserError):
            budget.action_approve()
        budget.unlink()

    def test_changes_after_approval_are_kept(self):
        self.budget.action_approve()
        self.env["club.budget.revise"].create({
            "budget_id": self.budget.id, "reason": "The rent went up",
        }).action_confirm()
        self.assertEqual(self.budget.state, "draft")
        self.assertFalse(self.budget.approval_date)
        self.line(self.field).planned_amount = 6300
        self.line(self.kit).unlink()
        history = " ".join(str(body) for body in self.budget.message_ids.mapped("body"))
        self.assertIn("The rent went up", history)
        self.assertIn("5,850", history)
        self.assertIn("6,300", history)
        self.assertIn("removed", history)
        with self.assertRaises(UserError):
            self.budget.unlink()

    def test_rejected_lines(self):
        Line = self.env["club.budget.line"]
        with self.assertRaises(ValidationError):
            Line.create({"budget_id": self.budget.id, "account_id": self.bank.id})

    def test_duplicate_prepares_next_year(self):
        self.budget.action_approve()
        copy = self.budget.copy()
        self.assertEqual(copy.name, "Budget 2028")
        self.assertEqual((copy.date_from, copy.date_to), (date(2028, 1, 1), date(2028, 12, 31)))
        self.assertEqual(copy.state, "draft")
        self.assertFalse(copy.has_been_approved or copy.approval_date or copy.actuals_to)
        self.assertEqual(copy.planned_result, self.budget.planned_result)

    def test_default_period(self):
        self.assertEqual(self.env["club.budget"]._default_period()["date_from"], date(2028, 1, 1))
        self.budget.unlink()
        with freeze_time("2026-12-29"):
            self.assertEqual(self.env["club.budget"]._default_period()["date_from"], date(2027, 1, 1))
        with freeze_time("2027-06-01"):
            self.assertEqual(self.env["club.budget"]._default_period()["date_from"], date(2027, 1, 1))

    def test_form_updates_totals_before_saving(self):
        with Form(self.budget) as form:
            with form.expense_line_ids.edit(0) as line:
                line.planned_amount = 5000
            with form.income_line_ids.new() as line:
                line.account_id = self.sponsors
                line.planned_amount = 10000
            self.assertEqual(form.planned_result, 24000 - 6000)
        self.assertEqual(self.line(self.sponsors).section, "income")
        self.assertEqual(self.budget.planned_result, 18000)

    def test_access(self):
        treasurer = new_test_user(self.env, "treasurer", "account.group_account_manager")
        helper = new_test_user(self.env, "helper", "account.group_account_invoice")
        coach = new_test_user(self.env, "coach", "base.group_user")
        self.entry("2027-02-01", self.field, -1300)
        for user in (treasurer, helper):
            self.assertEqual(self.line(self.field).with_user(user).actual_amount, 1300)
        self.budget.with_user(treasurer).action_approve()
        with self.assertRaises(AccessError):
            self.budget.with_user(helper).note = "x"
        with self.assertRaises(AccessError):
            self.budget.with_user(coach).read(["name"])

    def test_report(self):
        report = self.env["ir.actions.report"]
        name = "account_club_budget.report_club_budget"
        self.line(self.field).explanation = "9 x 650"
        html = report._render_qweb_html(name, self.budget.ids)[0].decode()
        self.assertIn("9 x 650", html)
        self.assertIn("Draft for the board", html)
        self.entry("2027-02-01", self.kit, -1200)
        self.budget.action_approve()
        html = report._render_qweb_html(name, self.budget.ids)[0].decode()
        self.assertIn("Over budget", html)
        self.assertIn("Approved on", html)
