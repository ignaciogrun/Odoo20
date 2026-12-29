from odoo import fields, models

# Which size on the player's profile an item is ordered in.
SIZE_FIELDS = [
    ("rugby_size_shorts", "Rugby Shorts"),
    ("rugby_size_gym_shorts", "Gym Shorts"),
    ("rugby_size_socks", "Socks"),
    ("rugby_size_shirt", "Shirt"),
    ("rugby_size_hoodie", "Hoodie"),
    ("rugby_size_tank", "Tank Top"),
]


class RugbyPosition(models.Model):
    _name = "rugby.position"
    _description = "Rugby Playing Position"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    unit = fields.Selection([("forward", "Forwards"), ("back", "Backs")], required=True, default="forward")
    active = fields.Boolean(default=True)

    _name_unique = models.Constraint("UNIQUE(name)", "This position is already on the list.")


class RugbyChatGroup(models.Model):
    _name = "rugby.chat.group"
    _description = "Club Group Chat"
    _order = "name"

    name = fields.Char(required=True)
    color = fields.Integer()

    _name_unique = models.Constraint("UNIQUE(name)", "This group chat is already on the list.")


class RugbyMerchItem(models.Model):
    _name = "rugby.merch.item"
    _description = "Club Merch Item"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    size_field = fields.Selection(SIZE_FIELDS, string="Size Taken From")
    named = fields.Boolean("Has a Name on It", help="Printed with the name the player chose for their gear.")
    rule = fields.Selection(
        [("early", "Paid dues by the early date"), ("paid", "Paid dues, any date"), ("everyone", "Everyone")],
        string="Free For", required=True, default="early",
    )

    _name_unique = models.Constraint("UNIQUE(name)", "This item is already on the list.")
