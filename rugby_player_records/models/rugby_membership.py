from odoo import api, fields, models

# What each hand mark shows as the dues status, while the player has no dues invoice in Odoo.
MARK_STATES = {"invoiced": "unpaid", "partial": "partial", "paid": "paid", "paid_early": "paid"}


class RugbyMembershipSeason(models.Model):
    _name = "rugby.membership.season"
    _description = "Membership Season"
    _inherit = ["mail.thread"]
    _order = "date_start desc, id desc"

    name = fields.Char(required=True, tracking=True, help="For example: 2026-2027")
    date_start = fields.Date(
        "Start Date", required=True, tracking=True,
        help="Dues invoices dated from this day count for this season.",
    )
    date_end = fields.Date("End Date", required=True, tracking=True)
    early_date = fields.Date(
        "Early Dues Date", tracking=True,
        help="Players whose dues are fully paid on or before this day get the early-dues merch.",
    )
    is_current = fields.Boolean("Current Season", tracking=True, copy=False)
    dues_product_ids = fields.Many2many(
        "product.product", string="Dues Products",
        help="An invoice counts as dues when one of its lines uses one of these products.",
    )
    merch_item_ids = fields.Many2many("rugby.merch.item", string="Merch This Season")
    membership_ids = fields.One2many("rugby.membership", "season_id", string="Players")

    player_count = fields.Integer("Number of Players", compute="_compute_counts")
    cipp_count = fields.Integer("CIPP Registered", compute="_compute_counts")
    paid_count = fields.Integer("Dues Paid", compute="_compute_counts")
    early_count = fields.Integer("Paid Early", compute="_compute_counts")

    _name_unique = models.Constraint("UNIQUE(name)", "A membership season with this name already exists.")
    _check_dates = models.Constraint("CHECK(date_end >= date_start)", "The season can't end before it starts.")
    _one_current = models.UniqueIndex("(is_current) WHERE is_current", "Only one season can be the current one.")

    @api.depends("membership_ids.cipp_state", "membership_ids.dues_state", "membership_ids.paid_early")
    def _compute_counts(self):
        for season in self:
            members = season.membership_ids
            season.player_count = len(members)
            season.cipp_count = len(members.filtered(lambda member: member.cipp_state == "registered"))
            season.paid_count = len(members.filtered(lambda member: member.dues_state == "paid"))
            season.early_count = len(members.filtered("paid_early"))

    def _leave_current(self):
        """The season that becomes current takes over from the one before it."""
        others = self.search([("is_current", "=", True), ("id", "not in", self.ids)])
        others.is_current = False
        others.flush_recordset(["is_current"])

    @api.model_create_multi
    def create(self, vals_list):
        if any(vals.get("is_current") for vals in vals_list):
            self._leave_current()
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("is_current"):
            self._leave_current()
        result = super().write(vals)
        if "merch_item_ids" in vals:
            self.membership_ids._sync_merch()
        return result

    def action_add_active_players(self):
        self.ensure_one()
        missing = self.env["res.partner"].search([
            ("rugby_status", "=", "active"), ("id", "not in", self.membership_ids.partner_id.ids),
        ])
        self.env["rugby.membership"].create([
            {"season_id": self.id, "partner_id": partner.id} for partner in missing
        ])
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success" if missing else "info",
                "message": self.env._("%s players added.", len(missing)) if missing
                else self.env._("All active players are already in this season."),
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def _open(self, xmlid, **context):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(xmlid)
        action["domain"] = [("season_id", "=", self.id)]
        action["context"] = {"default_season_id": self.id, **context}
        return action

    def action_open_members(self):
        return self._open("rugby_player_records.action_rugby_membership")

    def action_open_merch(self):
        return self._open("rugby_player_records.action_rugby_merch_line", search_default_to_order=1)


class RugbyMembership(models.Model):
    _name = "rugby.membership"
    _description = "Player Membership"
    _inherit = ["mail.thread"]
    _order = "season_id desc, partner_name, id"
    _rec_name = "partner_id"

    season_id = fields.Many2one("rugby.membership.season", required=True, index=True, ondelete="cascade")
    partner_id = fields.Many2one(
        "res.partner", string="Player", required=True, index=True, ondelete="cascade",
        domain=[("is_company", "=", False)],
    )
    partner_name = fields.Char(related="partner_id.name", store=True, string="Player Name")
    is_current = fields.Boolean(related="season_id.is_current", store=True)
    rugby_status = fields.Selection(related="partner_id.rugby_status", store=True)
    email = fields.Char(related="partner_id.email")
    phone = fields.Char(related="partner_id.phone")
    usa_rugby_id = fields.Char(related="partner_id.usa_rugby_id", readonly=False)

    cipp_state = fields.Selection(
        [("none", "Not Registered"), ("transfer", "Transfer Needed"), ("registered", "Registered")],
        string="CIPP", required=True, default="none", tracking=True,
    )
    cipp_date = fields.Date("CIPP Date", help="The day the player registered with USA Rugby.")

    dues_exempt = fields.Boolean("No Dues", tracking=True, help="For example a coach who doesn't pay dues.")
    dues_mark = fields.Selection(
        [("invoiced", "Invoiced"), ("partial", "Partly Paid"), ("paid", "Paid"), ("paid_early", "Paid Early")],
        string="Marked by Hand",
        tracking=True, copy=False,
        help="For dues handled outside Odoo. It creates no invoice and no payment. "
             "Once the player has a dues invoice in Odoo, that invoice decides the dues status.",
    )
    currency_id = fields.Many2one("res.currency", compute="_compute_currency_id")
    dues_mark_amount = fields.Monetary(
        "Paid So Far", tracking=True, copy=False,
        help="How much a player marked as Partly Paid has paid. For information only: it isn't a payment in Odoo.",
    )
    dues_invoice_ids = fields.Many2many(
        "account.move", string="Dues Invoices", compute="_compute_dues", store=True, compute_sudo=True,
        groups="account.group_account_readonly,account.group_account_invoice",
    )
    dues_state = fields.Selection(
        [("none", "Not Invoiced"), ("unpaid", "Not Paid"), ("partial", "Partly Paid"), ("paid", "Paid"),
         ("exempt", "No Dues")],
        string="Dues", compute="_compute_dues", store=True, compute_sudo=True, tracking=True,
    )
    dues_due_date = fields.Date("Due Date", compute="_compute_dues", store=True, compute_sudo=True)
    dues_paid_date = fields.Date(
        "Paid On", compute="_compute_dues", store=True, compute_sudo=True,
        help="The day of the last payment, once the dues are paid in full.",
    )
    paid_early = fields.Boolean("Paid Early", compute="_compute_paid_early", store=True)

    merch_override = fields.Selection(
        [("yes", "Give Free Merch"), ("no", "No Free Merch")], string="Board Decision", tracking=True,
        help="Leave empty to follow the rule on each item. The board can decide otherwise for one player.",
    )
    merch_reason = fields.Char("Reason", tracking=True)
    merch_line_ids = fields.One2many("rugby.merch.line", "membership_id", string="Merch")

    _amount_positive = models.Constraint("CHECK(dues_mark_amount >= 0)", "The amount paid can't be negative.")
    _player_once = models.Constraint("UNIQUE(season_id, partner_id)", "This player is already in this season.")

    @api.depends_context("company")
    def _compute_currency_id(self):
        self.currency_id = self.env.company.currency_id

    @api.depends(
        "dues_exempt", "dues_mark", "season_id.date_start", "season_id.date_end", "season_id.dues_product_ids",
        "partner_id.invoice_ids.state", "partner_id.invoice_ids.move_type", "partner_id.invoice_ids.payment_state",
        "partner_id.invoice_ids.amount_residual", "partner_id.invoice_ids.invoice_date",
        "partner_id.invoice_ids.invoice_date_due", "partner_id.invoice_ids.invoice_line_ids.product_id",
    )
    def _compute_dues(self):
        for member in self:
            season = member.season_id
            invoices = member.partner_id.invoice_ids.filtered(lambda move: (
                move.move_type == "out_invoice" and move.state == "posted" and move.payment_state != "reversed"
                and move.invoice_date and season.date_start and season.date_end
                and season.date_start <= move.invoice_date <= season.date_end
                and move.invoice_line_ids.product_id & season.dues_product_ids
            ))
            member.dues_invoice_ids = invoices
            still_open = invoices.filtered(lambda move: move.payment_state not in ("paid", "in_payment"))
            member.dues_due_date = min(filter(None, still_open.mapped("invoice_date_due")), default=False)
            member.dues_paid_date = False
            if member.dues_exempt:
                member.dues_state = "exempt"
            elif not invoices:
                member.dues_state = MARK_STATES.get(member.dues_mark, "none")
            elif not still_open:
                member.dues_state = "paid"
                member.dues_paid_date = member._last_payment_date(invoices)
            elif still_open < invoices or any(move.payment_state == "partial" for move in still_open):
                member.dues_state = "partial"
            else:
                member.dues_state = "unpaid"

    @api.model
    def _last_payment_date(self, invoices):
        receivable = invoices.line_ids.filtered(lambda line: line.account_type == "asset_receivable")
        dates = receivable.matched_credit_ids.credit_move_id.mapped("date")
        return max(dates or invoices.mapped("invoice_date"))

    @api.depends("dues_paid_date", "season_id.early_date", "dues_mark", "dues_state")
    def _compute_paid_early(self):
        for member in self:
            early = member.season_id.early_date
            member.paid_early = member.dues_state == "paid" and (
                member.dues_mark == "paid_early"
                or bool(early and member.dues_paid_date and member.dues_paid_date <= early))

    @api.onchange("cipp_state")
    def _onchange_cipp_state(self):
        if self.cipp_state == "registered" and not self.cipp_date:
            self.cipp_date = fields.Date.context_today(self)

    @api.model_create_multi
    def create(self, vals_list):
        members = super().create(vals_list)
        members._sync_merch()
        return members

    def _sync_merch(self):
        """One merch line per item of the season. Lines already ordered are kept."""
        vals_list = []
        for member in self:
            items = member.season_id.merch_item_ids
            member.merch_line_ids.filtered(
                lambda line: line.state == "to_order" and line.item_id not in items).unlink()
            vals_list += [
                {"membership_id": member.id, "item_id": item.id}
                for item in items - member.merch_line_ids.item_id
            ]
        self.env["rugby.merch.line"].create(vals_list)

    def action_mark_registered(self):
        for member in self:
            member.write({
                "cipp_state": "registered",
                "cipp_date": member.cipp_date or fields.Date.context_today(member),
            })

    def _mark_dues(self, mark):
        """Mark dues that were handled outside Odoo, and say who still follows something else."""
        self.dues_mark = mark
        if mark != "partial":
            self.dues_mark_amount = 0
        wanted = MARK_STATES.get(mark, "none")
        others = self.filtered(lambda member: member.dues_state != wanted)
        message = self.env._("Players updated: %s.", len(self))
        if others:
            message += " " + self.env._(
                "These keep the status of their invoice in Odoo, or are set to No Dues: %s",
                ", ".join(others.mapped("partner_id.name")))
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "warning" if others else "success",
                "sticky": bool(others),
                "message": message,
                "next": {"type": "ir.actions.client", "tag": "soft_reload"},
            },
        }

    def action_mark_invoiced(self):
        return self._mark_dues("invoiced")

    def action_mark_partial(self):
        return self._mark_dues("partial")

    def action_mark_paid(self):
        return self._mark_dues("paid")

    def action_mark_paid_early(self):
        return self._mark_dues("paid_early")

    def action_clear_dues_mark(self):
        return self._mark_dues(False)

    def action_open(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
        }

    def action_open_dues(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Dues Invoices"),
            "res_model": "account.move",
            "view_mode": "list,form",
            "domain": [("id", "in", self.dues_invoice_ids.ids)],
        }
