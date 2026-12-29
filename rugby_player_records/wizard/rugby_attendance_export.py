import io

import xlsxwriter
from dateutil.relativedelta import relativedelta

from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools import BinaryBytes


class RugbyAttendanceExport(models.TransientModel):
    _name = "rugby.attendance.export"
    _description = "Export Attendance"

    team_id = fields.Many2one("rugby.team", required=True, default=lambda self: self.env["rugby.practice"]._default_team())
    date_from = fields.Date("From", required=True, default=lambda self: fields.Date.context_today(self) - relativedelta(months=3))
    date_to = fields.Date("To", required=True, default=fields.Date.context_today)
    kind = fields.Selection(
        [("both", "Practices and matches"), ("practice", "Practices"), ("match", "Matches")],
        string="Include", required=True, default="both",
    )
    active_only = fields.Boolean("Active players only", default=True)
    file = fields.Binary(readonly=True, attachment=False)
    filename = fields.Char(readonly=True)

    def _get_sessions(self):
        """Columns of the sheet in date order: (date, title, cancelled, {partner: came?})."""
        self.ensure_one()
        sessions = []
        if self.kind != "match":
            practices = self.env["rugby.practice"].search([
                ("team_id", "=", self.team_id.id), ("state", "!=", "planned"),
                ("date", ">=", self.date_from), ("date", "<=", self.date_to),
            ])
            sessions += [(
                practice.date, self.env._("Practice"), practice.state == "cancelled",
                {line.partner_id: line.present for line in practice.line_ids},
            ) for practice in practices]
        if self.kind != "practice":
            matches = self.env["rugby.match"].search([
                ("team_id", "=", self.team_id.id), ("state", "!=", "scheduled"),
            ])
            for match in matches:
                day = fields.Datetime.context_timestamp(self, match.kickoff).date()
                if self.date_from <= day <= self.date_to:
                    sessions.append((day, match.opponent, match.state == "cancelled",
                                     {line.player_id: line.attended for line in match.lineup_ids}))
        return sorted(sessions, key=lambda session: session[:2])

    def action_export(self):
        self.ensure_one()
        if self.date_to < self.date_from:
            raise UserError(self.env._("The end date must be after the start date."))
        sessions = self._get_sessions()
        if not sessions:
            raise UserError(self.env._("There are no held practices or played matches for this team between these dates."))
        players = self.env["res.partner"].union(partner for session in sessions for partner in session[3])
        if self.active_only:
            players = players.filtered(lambda partner: partner.rugby_status == "active")
        self.write({
            "file": BinaryBytes(self._build_sheet(sessions, players.sorted("name"))),
            "filename": f"Attendance {self.team_id.name} {self.date_from} to {self.date_to}.xlsx",
        })
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{self._name}/{self.id}/file?download=true&filename_field=filename",
            "target": "download",
        }

    def _build_sheet(self, sessions, players):
        _t = self.env._
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {"in_memory": True})
        sheet = book.add_worksheet(_t("Attendance"))
        center = {"align": "center"}
        head = book.add_format({"bold": True, "bg_color": "#001243", "font_color": "#FFFFFF", "text_wrap": True, "valign": "vcenter"})
        head_date = book.add_format({"bold": True, "bg_color": "#001243", "font_color": "#FFFFFF", "num_format": "m/d", **center})
        yes = book.add_format({"bg_color": "#D5F0DC", **center})
        no = book.add_format({"font_color": "#98A2B3", **center})
        off = book.add_format({"bg_color": "#EEF0F4", "font_color": "#98A2B3", **center})
        bold, bold_center = book.add_format({"bold": True}), book.add_format({"bold": True, **center})
        percent = book.add_format({"num_format": "0%", **center})

        labels = [_t("Player"), _t("Position"), _t("Attended"), _t("Rate")]
        first, last = len(labels), len(labels) + len(sessions) - 1
        for column, label in enumerate(labels):
            sheet.write(0, column, label, head)
            sheet.write_blank(1, column, None, head)
        for column, (day, title, _cancelled, _came) in enumerate(sessions, first):
            sheet.write_datetime(0, column, fields.Datetime.to_datetime(day), head_date)
            sheet.write_string(1, column, title, head)

        for row, player in enumerate(players, 2):
            sheet.write_string(row, 0, player.name or "")
            sheet.write_string(row, 1, player.rugby_position_id.name or "")
            marks = []
            for column, (_day, _title, cancelled, came) in enumerate(sessions, first):
                if cancelled:
                    sheet.write_string(row, column, _t("CNCLD"), off)
                elif player not in came:
                    sheet.write_blank(row, column, None, no)
                else:
                    marks.append(bool(came[player]))
                    sheet.write_string(row, column, "y" if came[player] else "n", yes if came[player] else no)
            cells = "%s:%s" % (xlsxwriter.utility.xl_rowcol_to_cell(row, first), xlsxwriter.utility.xl_rowcol_to_cell(row, last))
            total = sum(marks)
            sheet.write_formula(row, 2, f'=COUNTIF({cells},"y")', book.add_format(center), total)
            sheet.write_formula(
                row, 3, f'=IFERROR(COUNTIF({cells},"y")/(COUNTIF({cells},"y")+COUNTIF({cells},"n")),"")',
                percent, total / len(marks) if marks else "")

        end = len(players) + 1
        sheet.write_string(end + 2, 0, _t("Headcount"), bold)
        for column, (_day, _title, cancelled, came) in enumerate(sessions, first):
            if cancelled:
                sheet.write_string(end + 2, column, _t("CNCLD"), off)
            elif players:
                cells = "%s:%s" % (xlsxwriter.utility.xl_rowcol_to_cell(2, column), xlsxwriter.utility.xl_rowcol_to_cell(end, column))
                sheet.write_formula(end + 2, column, f'=COUNTIF({cells},"y")', bold_center,
                                    sum(bool(came.get(player)) for player in players))
        sheet.set_column(0, 0, 24)
        sheet.set_column(1, 1, 16)
        sheet.set_column(2, 3, 10)
        sheet.set_column(first, last, 11)
        sheet.freeze_panes(2, first)
        if players:
            sheet.autofilter(1, 0, end, last)
        book.close()
        return output.getvalue()
