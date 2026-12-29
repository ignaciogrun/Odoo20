from odoo import api, fields, models


class RugbyMerchLine(models.Model):
    _name = "rugby.merch.line"
    _description = "Player Merch"
    _order = "season_id desc, item_id, partner_name, id"

    membership_id = fields.Many2one("rugby.membership", required=True, index=True, ondelete="cascade")
    season_id = fields.Many2one(related="membership_id.season_id", store=True, index=True)
    partner_id = fields.Many2one(related="membership_id.partner_id", store=True, index=True, string="Player")
    partner_name = fields.Char(related="partner_id.name", store=True, string="Player Name")
    rugby_status = fields.Selection(related="partner_id.rugby_status", store=True)
    item_id = fields.Many2one("rugby.merch.item", required=True, index=True, ondelete="restrict")
    size = fields.Char(compute="_compute_from_profile", store=True, readonly=False,
                       help="Comes from the player's profile until the item is ordered.")
    gear_name = fields.Char("Name on It", compute="_compute_from_profile", store=True, readonly=False)
    size_missing = fields.Boolean(compute="_compute_size_missing", store=True)
    free = fields.Boolean("Gets It Free", compute="_compute_free", store=True)
    state = fields.Selection(
        [("to_order", "Not Ordered"), ("ordered", "Ordered"), ("received", "Received")],
        string="Status", required=True, default="to_order",
    )
    date_received = fields.Date("Received On")
    quantity = fields.Integer(default=1, readonly=True, aggregator="sum")

    _item_once = models.Constraint(
        "UNIQUE(membership_id, item_id)", "This player already has this item in this season.",
    )

    @api.depends(
        "item_id.size_field", "item_id.named", "partner_id.rugby_gear_name", "partner_id.rugby_size_shorts",
        "partner_id.rugby_size_gym_shorts", "partner_id.rugby_size_socks", "partner_id.rugby_size_shirt",
        "partner_id.rugby_size_hoodie", "partner_id.rugby_size_tank",
    )
    def _compute_from_profile(self):
        for line in self:
            if line.state != "to_order":
                # What was ordered stays as ordered, even if the profile changes.
                line.size, line.gear_name = line.size, line.gear_name
                continue
            field = line.item_id.size_field
            value = line.partner_id[field] if field else False
            if value and line.partner_id._fields[field].type == "selection":
                value = value.upper()
            line.size = value
            line.gear_name = line.item_id.named and line.partner_id.rugby_gear_name

    @api.depends("size", "item_id.size_field")
    def _compute_size_missing(self):
        for line in self:
            line.size_missing = bool(line.item_id.size_field and not line.size)

    @api.depends("item_id.rule", "membership_id.paid_early", "membership_id.dues_state", "membership_id.merch_override")
    def _compute_free(self):
        for line in self:
            member = line.membership_id
            if member.merch_override:
                line.free = member.merch_override == "yes"
            else:
                line.free = {
                    "early": member.paid_early, "paid": member.dues_state == "paid", "everyone": True,
                }.get(line.item_id.rule, False)

    @api.depends("partner_id.name", "item_id.name")
    def _compute_display_name(self):
        for line in self:
            line.display_name = f"{line.item_id.name}: {line.partner_id.name}"

    def write(self, vals):
        if vals.get("state") == "received" and "date_received" not in vals:
            vals = {**vals, "date_received": fields.Date.context_today(self)}
        elif vals.get("state") in ("to_order", "ordered"):
            vals = {**vals, "date_received": False}
        return super().write(vals)

    def action_mark_ordered(self):
        self.filtered(lambda line: line.state == "to_order").state = "ordered"

    def action_mark_received(self):
        self.filtered(lambda line: line.state != "received").state = "received"

    def action_reset(self):
        self.state = "to_order"
