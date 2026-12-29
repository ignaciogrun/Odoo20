from odoo import api, fields, models

INTERNAL = "base.group_user"
SHIRT_SIZES = [(size.lower(), size) for size in (
    "XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL", "6XL", "7XL",
)]


class ResPartner(models.Model):
    _inherit = "res.partner"

    # Everything here is for the club's own users: portal users can't read it.
    rugby_status = fields.Selection(
        [("active", "Active"), ("inactive", "Not Active"), ("old_boy", "Old Boy")],
        string="Player Status", index=True, tracking=True, groups=INTERNAL,
        help="Leave empty for contacts who aren't players.",
    )
    rugby_team_ids = fields.Many2many("rugby.team", string="Teams", groups=INTERNAL)
    rugby_position_id = fields.Many2one("rugby.position", string="Primary Position", index=True, groups=INTERNAL)
    rugby_unit = fields.Selection(related="rugby_position_id.unit", string="Unit", store=True, groups=INTERNAL)
    rugby_secondary_position_ids = fields.Many2many(
        "rugby.position", "res_partner_rugby_secondary_position_rel", "partner_id", "position_id",
        string="Secondary Positions", groups=INTERNAL,
    )
    rugby_availability = fields.Selection(
        [("available", "Available"), ("returning", "Returning to Play"), ("out", "Not Available")],
        string="Availability", tracking=True, groups=INTERNAL,
        help="Whether the coach can pick this player now. Leave medical details out of Odoo.",
    )
    rugby_experience = fields.Selection(
        [("new", "New to Rugby"), ("1_2", "1 to 2 Years"), ("3_5", "3 to 5 Years"), ("6_plus", "6 Years or More")],
        string="Experience", groups=INTERNAL,
    )
    rugby_background = fields.Text(
        "Rugby Background", groups=INTERNAL, help="Previous clubs, college or level played.",
    )
    rugby_chat_group_ids = fields.Many2many("rugby.chat.group", string="Group Chats", groups=INTERNAL)
    usa_rugby_id = fields.Char("USA Rugby ID", copy=False, groups=INTERNAL)

    rugby_gear_name = fields.Char("Name on Gear", groups=INTERNAL)
    rugby_size_shorts = fields.Char("Rugby Shorts (inches)", groups=INTERNAL)
    rugby_size_gym_shorts = fields.Char("Gym Shorts (inches)", groups=INTERNAL)
    rugby_size_socks = fields.Char("Socks", groups=INTERNAL)
    rugby_size_shirt = fields.Selection(SHIRT_SIZES, "Shirt", groups=INTERNAL)
    rugby_size_hoodie = fields.Selection(SHIRT_SIZES, "Hoodie", groups=INTERNAL)
    rugby_size_tank = fields.Selection(SHIRT_SIZES, "Tank Top", groups=INTERNAL)

    rugby_membership_ids = fields.One2many("rugby.membership", "partner_id", string="Memberships", groups=INTERNAL)
    rugby_attendance_ids = fields.One2many("rugby.practice.player", "partner_id", string="Practices", groups=INTERNAL)
    rugby_lineup_ids = fields.One2many("rugby.match.player", "player_id", string="Team Sheets", groups=INTERNAL)

    # From the membership season marked as current.
    rugby_current_membership_id = fields.Many2one(
        "rugby.membership", string="Current Membership", compute="_compute_rugby_current", store=True, groups=INTERNAL,
    )
    rugby_cipp_state = fields.Selection(
        related="rugby_current_membership_id.cipp_state", string="CIPP", store=True, groups=INTERNAL,
    )
    rugby_dues_state = fields.Selection(
        related="rugby_current_membership_id.dues_state", string="Dues", store=True, groups=INTERNAL,
    )

    rugby_last_seen = fields.Date("Last Seen", compute="_compute_rugby_attendance", store=True, groups=INTERNAL)
    rugby_practice_count = fields.Integer(
        "Practices Attended", compute="_compute_rugby_attendance", store=True, groups=INTERNAL,
    )
    rugby_match_count = fields.Integer(
        "Matches Attended", compute="_compute_rugby_attendance", store=True, groups=INTERNAL,
    )

    rugby_same_name_id = fields.Many2one(
        "res.partner", string="Same Name", compute="_compute_rugby_same_name", groups=INTERNAL,
    )

    @api.depends("name", "rugby_status")
    def _compute_rugby_same_name(self):
        """Another player with the same first AND last name is probably the same person entered twice."""
        for partner in self:
            name = " ".join((partner.name or "").split())
            partner.rugby_same_name_id = partner.rugby_status and name and self.search([
                ("name", "=ilike", name), ("rugby_status", "!=", False), ("id", "!=", partner._origin.id),
            ], limit=1)

    @api.depends("rugby_membership_ids.season_id.is_current")
    def _compute_rugby_current(self):
        for partner in self:
            partner.rugby_current_membership_id = partner.rugby_membership_ids.filtered("season_id.is_current")[:1]

    @api.depends(
        "rugby_attendance_ids.present", "rugby_attendance_ids.practice_id.state", "rugby_attendance_ids.practice_id.date",
        "rugby_lineup_ids.attended", "rugby_lineup_ids.match_state", "rugby_lineup_ids.kickoff",
    )
    def _compute_rugby_attendance(self):
        for partner in self:
            practices = partner.rugby_attendance_ids.filtered(
                lambda line: line.present and line.practice_id.state == "held").practice_id
            matches = partner.rugby_lineup_ids.filtered(
                lambda line: line.attended and line.match_state == "played").match_id
            days = practices.mapped("date") + [
                fields.Datetime.context_timestamp(match, match.kickoff).date() for match in matches if match.kickoff]
            partner.rugby_practice_count = len(practices)
            partner.rugby_match_count = len(matches)
            partner.rugby_last_seen = max(days, default=False)

    def action_open_rugby_attendance(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id("rugby_player_records.action_rugby_attendance_report")
        action["domain"] = [("partner_id", "=", self.id)]
        action["view_mode"] = "list,pivot,graph"
        action["views"] = [(False, "list"), (False, "pivot"), (False, "graph")]
        action["context"] = {}
        return action
