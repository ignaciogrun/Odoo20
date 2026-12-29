from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import formatLang

from .club_budget import AHEAD_TOLERANCE


class ClubBudgetLine(models.Model):
    _name = "club.budget.line"
    _description = "Club Budget Line"
    _order = "section desc, sequence, id"
    _rec_name = "account_id"
    _check_company_auto = True

    budget_id = fields.Many2one("club.budget", "Yearly Budget", required=True, index=True, ondelete="cascade")
    company_id = fields.Many2one(related="budget_id.company_id", store=True, precompute=True)
    currency_id = fields.Many2one(related="budget_id.currency_id")
    sequence = fields.Integer(default=1000)
    account_id = fields.Many2one(
        "account.account", string="Account", required=True, ondelete="restrict", check_company=True,
        domain="[('internal_group', 'in', ('income', 'expense'))]")
    section = fields.Selection(
        [("income", "Money In"), ("expense", "Money Out")],
        compute="_compute_section", store=True, precompute=True)
    planned_amount = fields.Monetary(
        "Budget", help="You can type a sum, such as =28*2*250, and Odoo works it out")
    explanation = fields.Char(
        "How It Was Worked Out", help="For example: 28 players × 2 seasons × $250")

    last_year_amount = fields.Monetary("Last Year", compute="_compute_actual")
    actual_amount = fields.Monetary("Actual", compute="_compute_actual")
    remaining_amount = fields.Monetary(
        "Remaining", compute="_compute_actual", help="Income still to come, or money left to spend")
    used_share = fields.Float("% of Budget", compute="_compute_actual")
    check_status = fields.Selection(
        [
            ("ok", "On track"),
            ("ahead", "Ahead of the year"),
            ("over", "Over budget"),
            ("unplanned", "Not in budget"),
        ],
        "Check", compute="_compute_actual")

    _account_uniq = models.Constraint(
        "UNIQUE(budget_id, account_id)",
        "Each account can have only one line in a budget.",
    )
    _planned_positive = models.Constraint(
        "CHECK(planned_amount >= 0)",
        "Enter budget amounts as positive numbers, for costs too.",
    )

    @api.depends("account_id")
    def _compute_section(self):
        for line in self:
            group = line.account_id.internal_group
            line.section = group if group in ("income", "expense") else False

    @api.constrains("account_id")
    def _check_account(self):
        if any(not line.section for line in self):
            raise ValidationError(self.env._("A budget only takes income and expense accounts."))

    @api.depends(
        "account_id", "planned_amount", "budget_id.company_id",
        "budget_id.date_from", "budget_id.date_to", "budget_id.actuals_date")
    def _compute_actual(self):
        for budget, lines in self.grouped("budget_id").items():
            actuals = last_year = {}
            if budget:
                actuals = budget._get_actuals(budget.date_from, budget.actuals_date)
                last_year = budget._get_actuals(*budget._get_last_year_period())
            for line in lines:
                account = line.account_id._origin
                planned = line.planned_amount
                actual = actuals.get(account, 0.0)
                line.last_year_amount = last_year.get(account, 0.0)
                line.actual_amount = actual
                line.remaining_amount = planned - actual
                line.used_share = actual / planned if planned else 0.0
                line.check_status = line._get_check_status(planned, actual, budget.year_share)

    def _get_check_status(self, planned, actual, year_share):
        """Only costs are checked: income above the plan is good news, and late income shows
        in the Remaining column."""
        self.ensure_one()
        if self.account_id.internal_group != "expense":
            return False
        compare = (self.currency_id or self.env.company.currency_id).compare_amounts
        if not planned:
            return "unplanned" if compare(actual, 0) > 0 else "ok"
        if compare(actual, planned) > 0:
            return "over"
        return "ahead" if actual / planned > year_share + AHEAD_TOLERANCE else "ok"

    def _check_unlocked(self):
        if any(line.budget_id.state == "approved" for line in self):
            raise UserError(self.env._("This budget is approved. Use Change Budget to change its amounts."))

    def _log_change(self, body):
        """Once a budget has been approved, keep every later change in its history."""
        self.ensure_one()
        if self.budget_id.has_been_approved:
            self.budget_id.message_post(body=body)

    def _format(self, amount):
        return formatLang(self.env, amount, currency_obj=self.currency_id)

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        # A line without an amount doesn't change the plan: it only makes a cost visible.
        lines.filtered("planned_amount")._check_unlocked()
        for line in lines.filtered("planned_amount"):
            line._log_change(self.env._(
                "%(account)s added: %(amount)s", account=line.account_id.display_name,
                amount=line._format(line.planned_amount)))
        return lines

    def write(self, vals):
        if not {"planned_amount", "account_id", "budget_id"} & vals.keys():
            return super().write(vals)
        self._check_unlocked()
        before = {line: (line.account_id, line.planned_amount) for line in self}
        result = super().write(vals)
        self._check_unlocked()
        for line, (account, amount) in before.items():
            if line.account_id != account or line.currency_id.compare_amounts(line.planned_amount, amount):
                line._log_change(self.env._(
                    "%(old_account)s %(old)s changed to %(new_account)s %(new)s",
                    old_account=account.display_name, old=line._format(amount),
                    new_account=line.account_id.display_name, new=line._format(line.planned_amount)))
        return result

    @api.ondelete(at_uninstall=False)
    def _unlink_except_approved(self):
        planned = self.filtered("planned_amount")
        planned._check_unlocked()
        for line in planned:
            line._log_change(self.env._(
                "%(account)s removed: %(amount)s", account=line.account_id.display_name,
                amount=line._format(line.planned_amount)))

    def action_view_entries(self):
        self.ensure_one()
        budget = self.budget_id
        return {
            "type": "ir.actions.act_window",
            "name": self.account_id.display_name,
            "res_model": "account.move.line",
            "views": [[False, "list"], [False, "form"]],
            "domain": [
                ("account_id", "=", self.account_id.id),
                ("company_id", "child_of", budget.company_id.id),
                ("parent_state", "=", "posted"),
                ("date", ">=", fields.Date.to_string(budget.date_from)),
                ("date", "<=", fields.Date.to_string(budget.actuals_date)),
            ],
            "context": {"create": False},
        }
