from odoo import fields, models


class RugbyMatchPlayer(models.Model):
    _inherit = "rugby.match.player"

    attended = fields.Boolean("Showed Up", help="Tick the players who came to the match.")

    def _tag_players(self):
        super()._tag_players()
        self.player_id.filtered(lambda partner: not partner.rugby_status).sudo().rugby_status = "active"


class RugbyMatch(models.Model):
    _inherit = "rugby.match"

    attended_count = fields.Integer("Showed Up", compute="_compute_attended_count")

    def _compute_attended_count(self):
        for match in self:
            match.attended_count = len(match.lineup_ids.filtered("attended"))

    def action_everyone_attended(self):
        self.lineup_ids.attended = True
