from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

# How far ahead of the calendar a cost can run before it is flagged.
AHEAD_TOLERANCE = 0.15


class ClubBudget(models.Model):
    _name = "club.budget"
    _description = "Club Budget"
    _inherit = ["mail.thread"]
    _order = "date_from desc, id desc"
    _check_company_auto = True

    name = fields.Char(
        compute="_compute_name", store=True, readonly=False, required=True, precompute=True, tracking=True)
    company_id = fields.Many2one(
        "res.company", required=True, index=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related="company_id.currency_id")
    date_from = fields.Date(
        "Start Date", required=True, tracking=True, default=lambda self: self._default_period()["date_from"])
    date_to = fields.Date(
        "End Date", required=True, tracking=True, default=lambda self: self._default_period()["date_to"])
    state = fields.Selection(
        [("draft", "Draft"), ("approved", "Approved")],
        default="draft", required=True, copy=False, tracking=True)
    approval_date = fields.Date(
        "Approved On", copy=False, tracking=True, help="Date of the board meeting that approved this budget")
    approval_note = fields.Char(
        "Minutes Reference", copy=False, tracking=True, help="Where the approval is recorded")
    has_been_approved = fields.Boolean(copy=False, readonly=True)
    note = fields.Text("Notes")

    line_ids = fields.One2many("club.budget.line", "budget_id", string="Lines", copy=True)
    income_line_ids = fields.One2many(
        "club.budget.line", "budget_id", string="Money In", domain=[("section", "=", "income")])
    expense_line_ids = fields.One2many(
        "club.budget.line", "budget_id", string="Money Out", domain=[("section", "=", "expense")])

    actuals_to = fields.Date(
        "Actuals Up To", copy=False,
        help="Leave empty to count everything up to today. For a monthly report, pick the last day of the month.")
    actuals_date = fields.Date(compute="_compute_year_share")
    year_share = fields.Float(
        "Share of the Year Gone", compute="_compute_year_share",
        help="A cost is flagged when it runs more than 15 points ahead of this figure")

    planned_income = fields.Monetary("Planned Income", compute="_compute_planned", store=True)
    planned_expense = fields.Monetary("Planned Costs", compute="_compute_planned", store=True)
    planned_result = fields.Monetary(
        "Planned Left Over", compute="_compute_planned", store=True, help="Planned income minus planned costs")
    actual_income = fields.Monetary("Actual Income", compute="_compute_actual")
    actual_expense = fields.Monetary("Actual Costs", compute="_compute_actual")
    actual_result = fields.Monetary(
        "Actual Left Over", compute="_compute_actual",
        help="Income minus costs so far, on every account. This is the profit in Odoo's Profit and Loss.")
    missing_account_ids = fields.Many2many(
        "account.account", string="Accounts Without a Line", compute="_compute_actual")

    _check_dates = models.Constraint(
        "CHECK(date_to >= date_from)",
        "The budget can't end before it starts.",
    )

    @api.model
    def _default_period(self):
        """The year after the latest budget. For the first budget, the fiscal year in progress,
        or the next one during the last three months, when clubs plan ahead."""
        company = self.env.company
        latest = self.search([("company_id", "=", company.id)], order="date_to desc", limit=1)
        if latest:
            day = latest.date_to + timedelta(days=1)
        else:
            day = fields.Date.context_today(self) + relativedelta(months=3)
        return company.compute_fiscalyear_dates(day)

    @api.depends("date_from", "date_to")
    def _compute_name(self):
        for budget in self:
            if not (budget.date_from and budget.date_to):
                budget.name = budget.name or False
                continue
            first, last = budget.date_from.year, budget.date_to.year
            years = str(first) if first == last else f"{first}-{last}"
            budget.name = self.env._("Budget %(years)s", years=years)

    @api.depends("date_from", "date_to", "actuals_to")
    @api.depends_context("tz")
    def _compute_year_share(self):
        today = fields.Date.context_today(self)
        for budget in self:
            if not (budget.date_from and budget.date_to) or budget.date_to < budget.date_from:
                budget.actuals_date = False
                budget.year_share = 0.0
                continue
            day = min(budget.actuals_to or today, budget.date_to)
            budget.actuals_date = day
            gone = max((day - budget.date_from).days + 1, 0)
            budget.year_share = gone / ((budget.date_to - budget.date_from).days + 1)

    @api.depends("income_line_ids.planned_amount", "expense_line_ids.planned_amount")
    def _compute_planned(self):
        for budget in self:
            budget.planned_income = sum(budget.income_line_ids.mapped("planned_amount"))
            budget.planned_expense = sum(budget.expense_line_ids.mapped("planned_amount"))
            budget.planned_result = budget.planned_income - budget.planned_expense

    @api.depends("company_id", "date_from", "actuals_date", "income_line_ids.account_id", "expense_line_ids.account_id")
    def _compute_actual(self):
        for budget in self:
            totals = budget._get_actuals(budget.date_from, budget.actuals_date)
            budget.actual_income = sum(a for account, a in totals.items() if account.internal_group == "income")
            budget.actual_expense = sum(a for account, a in totals.items() if account.internal_group == "expense")
            budget.actual_result = budget.actual_income - budget.actual_expense
            planned = (budget.income_line_ids | budget.expense_line_ids).account_id._origin
            budget.missing_account_ids = budget._sort_accounts(
                account for account, amount in totals.items()
                if account not in planned and not budget.company_id.currency_id.is_zero(amount))

    def _sort_accounts(self, accounts):
        accounts = self.env["account.account"].union(accounts)
        return accounts.with_company(self.company_id).sorted(lambda a: (a.code or "", a.id)).with_env(self.env)

    def _get_actuals(self, date_from, date_to):
        """Posted income and costs by account over a period, both as positive amounts.
        Same entries as the Profit and Loss report: posted, by accounting date."""
        self.ensure_one()
        if not (date_from and date_to and self.company_id) or date_to < date_from:
            return {}
        groups = self.env["account.move.line"]._read_group(
            Domain([
                ("company_id", "child_of", self.company_id.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", date_from),
                ("date", "<=", date_to),
                ("account_id.internal_group", "in", ("income", "expense")),
            ]),
            ["account_id"], ["balance:sum"],
        )
        return {
            account: -balance if account.internal_group == "income" else balance
            for account, balance in groups
        }

    def _get_last_year_period(self):
        """The same period one year earlier. The end is worked out from the day after it, so
        that a period ending on the last day of February keeps doing so in a leap year."""
        self.ensure_one()
        if not (self.date_from and self.date_to):
            return False, False
        year = relativedelta(years=1)
        return self.date_from - year, self.date_to + timedelta(days=1) - year - timedelta(days=1)

    def copy_data(self, default=None):
        """Duplicating a budget prepares the following year."""
        default = dict(default or {})
        vals_list = super().copy_data(default)
        for budget, vals in zip(self, vals_list):
            if "date_from" not in default and "date_to" not in default:
                year = relativedelta(years=1)
                vals["date_from"] = budget.date_from + year
                vals["date_to"] = budget.date_to + timedelta(days=1) + year - timedelta(days=1)
            if "name" not in default:
                vals.pop("name", None)
        return vals_list

    def write(self, vals):
        if {"date_from", "date_to", "company_id"} & vals.keys() and "approved" in self.mapped("state"):
            raise UserError(self.env._("This budget is approved. Use Change Budget before changing its period."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_approved(self):
        if any(budget.has_been_approved for budget in self):
            raise UserError(self.env._("A budget that the board has approved can't be deleted."))

    def _add_accounts(self, accounts):
        self.ensure_one()
        new = self._sort_accounts([accounts - self.line_ids.account_id])
        last = max(self.line_ids.mapped("sequence"), default=0)
        self.env["club.budget.line"].create([
            {"budget_id": self.id, "account_id": account.id, "sequence": last + 10 * index}
            for index, account in enumerate(new, start=1)
        ])
        return new

    def action_add_last_year_accounts(self):
        """Give a line to every account used last year. The amounts stay at zero on purpose:
        last year's figure is shown next to them, and each one should be planned."""
        self.ensure_one()
        date_from, date_to = self._get_last_year_period()
        totals = self._get_actuals(date_from, date_to)
        used = self.env["account.account"].union(
            account for account, amount in totals.items() if not self.currency_id.is_zero(amount))
        if not used:
            raise UserError(self.env._(
                "Odoo has no posted income or costs between %(start)s and %(end)s. Add the lines by hand.",
                start=fields.Date.to_string(date_from), end=fields.Date.to_string(date_to)))
        if not self._add_accounts(used):
            raise UserError(self.env._("Every account used last year already has a line."))

    def action_add_missing_accounts(self):
        for budget in self:
            budget._add_accounts(budget.missing_account_ids)

    def action_approve(self):
        for budget in self:
            if budget.state != "draft":
                continue
            if not (budget.planned_income or budget.planned_expense):
                raise UserError(self.env._("Enter the planned amounts before approving the budget."))
            budget.write({
                "state": "approved",
                "has_been_approved": True,
                "approval_date": budget.approval_date or fields.Date.context_today(budget),
            })

    def action_open_revise(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Change Budget"),
            "res_model": "club.budget.revise",
            "view_mode": "form",
            "target": "new",
            "context": {"default_budget_id": self.id},
        }
