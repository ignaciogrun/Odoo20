from odoo import Command, api, fields, models


class RugbyPractice(models.Model):
    _name = "rugby.practice"
    _description = "Practice"
    _inherit = ["mail.thread"]
    _order = "date desc, id desc"

    name = fields.Char(compute="_compute_name", store=True)
    team_id = fields.Many2one("rugby.team", required=True, index=True, tracking=True, default=lambda self: self._default_team())
    date = fields.Date(required=True, index=True, tracking=True, default=fields.Date.context_today)
    state = fields.Selection(
        [("planned", "Planned"), ("held", "Held"), ("cancelled", "Cancelled")],
        required=True, default="planned", tracking=True, copy=False,
    )
    note = fields.Char()
    line_ids = fields.One2many("rugby.practice.player", "practice_id", string="Attendance")
    present_count = fields.Integer("Present", compute="_compute_counts", store=True)
    player_count = fields.Integer("Players", compute="_compute_counts", store=True)

    _team_day = models.Constraint("UNIQUE(team_id, date)", "This team already has a practice on that day.")

    @api.model
    def _default_team(self):
        last = self.search([], order="id desc", limit=1)
        return last.team_id or self.env["rugby.team"].search([], limit=1)

    @api.depends("team_id.name", "date")
    def _compute_name(self):
        for practice in self:
            day = practice.date.strftime("%m/%d/%Y") if practice.date else ""
            practice.name = " ".join(filter(None, [practice.team_id.name, day]))

    @api.depends("line_ids.present", "state")
    def _compute_counts(self):
        for practice in self:
            practice.player_count = len(practice.line_ids)
            practice.present_count = 0 if practice.state == "cancelled" else len(practice.line_ids.filtered("present"))

    @api.model_create_multi
    def create(self, vals_list):
        practices = super().create(vals_list)
        practices.filtered(lambda practice: not practice.line_ids).action_add_players()
        return practices

    @api.onchange("team_id")
    def _onchange_team_id(self):
        # Show the list to tick right away, before the practice is saved.
        if not self._origin:
            players = self._get_missing_players(self.env["res.partner"])
            self.line_ids = [Command.clear()] + [Command.create({"partner_id": player.id}) for player in players]

    def _get_missing_players(self, listed):
        """The team's active players. Players without a team belong to all of them."""
        self.ensure_one()
        return self.env["res.partner"].search([
            ("rugby_status", "=", "active"), ("id", "not in", listed.ids),
            "|", ("rugby_team_ids", "in", self.team_id.ids), ("rugby_team_ids", "=", False),
        ])

    def action_add_players(self):
        for practice in self:
            players = practice._get_missing_players(practice.line_ids.partner_id)
            practice.line_ids.create([
                {"practice_id": practice.id, "partner_id": player.id} for player in players
            ])

    def action_everyone(self):
        self.line_ids.present = True

    def action_held(self):
        self.state = "held"

    def action_cancel(self):
        self.state = "cancelled"

    def action_plan(self):
        self.state = "planned"


class RugbyPracticePlayer(models.Model):
    _name = "rugby.practice.player"
    _description = "Practice Attendance"
    _order = "partner_name, id"
    _rec_name = "partner_id"

    practice_id = fields.Many2one("rugby.practice", required=True, index=True, ondelete="cascade")
    partner_id = fields.Many2one(
        "res.partner", string="Player", required=True, index=True, ondelete="restrict",
        domain=[("is_company", "=", False)],
    )
    partner_name = fields.Char(related="partner_id.name", store=True, string="Player Name")
    position_id = fields.Many2one(related="partner_id.rugby_position_id", string="Position")
    present = fields.Boolean()
    note = fields.Char(help="For example: late, or let the coach know he couldn't come.")

    _player_once = models.Constraint("UNIQUE(practice_id, partner_id)", "This player is already on the list.")

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        # Someone added by hand at their first practice becomes a player.
        lines.partner_id.filtered(lambda partner: not partner.rugby_status).sudo().rugby_status = "active"
        return lines
