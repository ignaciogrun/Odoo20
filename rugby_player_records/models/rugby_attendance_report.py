from odoo import fields, models
from odoo.tools import SQL

# Fields the query reads: pending changes to them are saved before it runs.
SOURCES = {
    "res.partner": ["rugby_position_id"],
    "rugby.practice": ["team_id", "date", "state"],
    "rugby.practice.player": ["practice_id", "partner_id", "present"],
    "rugby.match": ["team_id", "kickoff", "state"],
    "rugby.match.player": ["match_id", "player_id", "attended"],
}


class RugbyAttendanceReport(models.Model):
    _name = "rugby.attendance.report"
    _description = "Attendance"
    _auto = False
    _order = "date desc, partner_id"
    _rec_name = "partner_id"

    partner_id = fields.Many2one("res.partner", string="Player", readonly=True)
    rugby_status = fields.Selection(related="partner_id.rugby_status")
    position_id = fields.Many2one("rugby.position", string="Primary Position", readonly=True)
    team_id = fields.Many2one("rugby.team", readonly=True)
    kind = fields.Selection([("practice", "Practice"), ("match", "Match")], string="Type", readonly=True)
    practice_id = fields.Many2one("rugby.practice", readonly=True)
    match_id = fields.Many2one("rugby.match", readonly=True)
    date = fields.Date(readonly=True)
    present = fields.Integer("Attended", readonly=True, aggregator="sum")
    rate = fields.Float("Attendance %", readonly=True, aggregator="avg")

    @property
    def _table_sql(self) -> SQL:
        # Match rows get odd ids and practice rows even ones, so they never clash.
        to_flush = [self.env[model]._fields[name] for model, names in SOURCES.items() for name in names]
        return SQL("""(
            SELECT line.id * 2 AS id, line.partner_id, partner.rugby_position_id AS position_id, practice.team_id,
                   'practice' AS kind, practice.id AS practice_id, NULL::integer AS match_id, practice.date,
                   CASE WHEN line.present THEN 1 ELSE 0 END AS present,
                   CASE WHEN line.present THEN 1.0 ELSE 0.0 END AS rate
              FROM rugby_practice_player line
              JOIN rugby_practice practice ON practice.id = line.practice_id AND practice.state = 'held'
              JOIN res_partner partner ON partner.id = line.partner_id
             UNION ALL
            SELECT line.id * 2 + 1, line.player_id, partner.rugby_position_id, match.team_id,
                   'match', NULL::integer, match.id, (match.kickoff AT TIME ZONE 'UTC' AT TIME ZONE %(tz)s)::date,
                   CASE WHEN line.attended THEN 1 ELSE 0 END,
                   CASE WHEN line.attended THEN 1.0 ELSE 0.0 END
              FROM rugby_match_player line
              JOIN rugby_match match ON match.id = line.match_id AND match.state = 'played'
              JOIN res_partner partner ON partner.id = line.player_id
        )""", tz=str(self.env.tz), to_flush=to_flush)
