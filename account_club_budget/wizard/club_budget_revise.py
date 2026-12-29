from odoo import fields, models


class ClubBudgetRevise(models.TransientModel):
    _name = "club.budget.revise"
    _description = "Change an Approved Budget"

    budget_id = fields.Many2one("club.budget", required=True, ondelete="cascade")
    reason = fields.Text(required=True)

    def action_confirm(self):
        self.ensure_one()
        budget = self.budget_id
        if budget.state == "approved":
            budget.message_post(body=self.env._("Opened for changes. Reason: %(reason)s", reason=self.reason))
            budget.write({"state": "draft", "approval_date": False, "approval_note": False})
        return {"type": "ir.actions.act_window_close"}
