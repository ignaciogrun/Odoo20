import io
from datetime import date, datetime

from openpyxl import load_workbook
from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestPlayerRecords(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.partner"].search([("rugby_status", "=", "active")]).rugby_status = "inactive"
        cls.team = cls.env["rugby.team"].create({"name": "Test XV"})
        cls.dues = cls.env["product.product"].create({"name": "Club dues", "type": "service"})
        cls.hoodie = cls.env["rugby.merch.item"].create(
            {"name": "Test Hoodie", "size_field": "rugby_size_hoodie", "named": True, "rule": "early"})
        cls.tee = cls.env["rugby.merch.item"].create(
            {"name": "Test Tee", "size_field": "rugby_size_shirt", "rule": "paid"})
        cls.season = cls.env["rugby.membership.season"].create({
            "name": "Test 2026-2027", "date_start": "2026-08-01", "date_end": "2027-07-31", "early_date": "2026-10-01",
            "is_current": True, "dues_product_ids": [Command.set(cls.dues.ids)],
            "merch_item_ids": [Command.set((cls.hoodie | cls.tee).ids)],
        })
        cls.alex, cls.sam = cls.env["res.partner"].create([
            {"name": "Alex Reed", "rugby_status": "active", "rugby_size_hoodie": "2xl", "rugby_gear_name": "Reedy"},
            {"name": "Sam Reed", "rugby_status": "active", "rugby_size_shirt": "m"},
        ])
        cls.season.action_add_active_players()
        cls.alex_member = cls.season.membership_ids.filtered(lambda member: member.partner_id == cls.alex)
        cls.sam_member = cls.season.membership_ids - cls.alex_member

    def bill(self, partner, day="2026-09-01", amount=300, product=None):
        invoice = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": partner.id, "invoice_date": day,
            "invoice_line_ids": [Command.create(
                {"product_id": (product or self.dues).id, "price_unit": amount, "tax_ids": [Command.clear()]})],
        })
        invoice.action_post()
        return invoice

    def pay(self, invoice, day, amount=None):
        values = {"payment_date": day, **({"amount": amount} if amount else {})}
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids).create(values)._create_payments()

    # Dues -----------------------------------------------------------------

    def test_dues_follow_the_players_own_invoice(self):
        self.assertEqual(self.alex_member.dues_state, "none")
        invoice = self.bill(self.alex)
        self.assertEqual(self.alex_member.dues_state, "unpaid")
        self.pay(invoice, "2026-09-10", 100)
        self.assertEqual(self.alex_member.dues_state, "partial")
        self.assertFalse(self.alex_member.dues_paid_date)
        self.pay(invoice, "2026-09-20")
        self.assertEqual(self.alex_member.dues_state, "paid")
        self.assertEqual(self.alex_member.dues_paid_date, date(2026, 9, 20))
        self.assertEqual(self.alex.rugby_dues_state, "paid")
        self.assertEqual(self.sam_member.dues_state, "none", "the same last name must not count")

    def test_early_date_decides_free_merch(self):
        self.pay(self.bill(self.alex), "2026-10-01")
        self.pay(self.bill(self.sam), "2026-10-02")
        self.assertTrue(self.alex_member.paid_early, "the early date itself still counts")
        self.assertFalse(self.sam_member.paid_early)
        free = lambda member: member.merch_line_ids.filtered("free").item_id  # noqa: E731
        self.assertEqual(free(self.alex_member), self.hoodie | self.tee)
        self.assertEqual(free(self.sam_member), self.tee)
        self.season.early_date = "2026-10-05"
        self.assertEqual(free(self.sam_member), self.hoodie | self.tee)
        self.sam_member.merch_override = "no"
        self.assertFalse(free(self.sam_member))

    def test_other_invoices_and_other_years_do_not_count(self):
        self.pay(self.bill(self.alex, product=self.product_a), "2026-09-02")
        self.pay(self.bill(self.alex, day="2026-07-31"), "2026-07-31")
        self.assertEqual(self.alex_member.dues_state, "none")

    def test_a_cancelled_invoice_or_payment_is_followed(self):
        invoice = self.bill(self.alex)
        self.pay(invoice, "2026-09-20")
        invoice.line_ids.remove_move_reconcile()
        self.assertEqual(self.alex_member.dues_state, "unpaid")
        invoice.button_draft()
        self.assertEqual(self.alex_member.dues_state, "none")

    def test_two_instalments(self):
        first, second = self.bill(self.alex, amount=150), self.bill(self.alex, amount=150)
        self.pay(first, "2026-09-02")
        self.assertEqual(self.alex_member.dues_state, "partial")
        self.pay(second, "2026-11-02")
        self.assertEqual((self.alex_member.dues_state, self.alex_member.paid_early), ("paid", False))

    def test_no_dues(self):
        self.alex_member.dues_exempt = True
        self.assertEqual(self.alex_member.dues_state, "exempt")

    def run_action(self, name, members):
        return self.env.ref(f"rugby_player_records.{name}").with_context(
            active_model="rugby.membership", active_ids=members.ids, active_id=members[:1].id).run()

    def test_marking_dues_by_hand(self):
        both = self.alex_member | self.sam_member
        self.run_action("action_server_mark_invoiced", both)
        self.assertEqual(both.mapped("dues_state"), ["unpaid", "unpaid"])
        self.assertFalse(any(both.mapped("paid_early")))
        self.run_action("action_server_mark_paid_early", self.alex_member)
        self.assertEqual((self.alex_member.dues_state, self.alex_member.paid_early), ("paid", True))
        self.assertFalse(self.alex_member.dues_paid_date, "no payment date is made up")
        self.assertEqual(self.alex_member.merch_line_ids.filtered("free").item_id, self.hoodie | self.tee)
        self.assertEqual((self.season.paid_count, self.season.early_count), (1, 1))
        self.assertFalse(self.alex.invoice_ids, "marking creates no accounting entries")
        self.run_action("action_server_clear_dues_mark", both)
        self.assertEqual(both.mapped("dues_state"), ["none", "none"])
        self.assertFalse(self.alex_member.paid_early)

    def test_marking_a_partial_payment(self):
        self.run_action("action_server_mark_partial", self.alex_member)
        self.alex_member.dues_mark_amount = 150
        self.assertEqual((self.alex_member.dues_state, self.alex_member.paid_early), ("partial", False))
        self.assertFalse(self.alex_member.merch_line_ids.filtered("free"))
        self.run_action("action_server_mark_partial", self.alex_member)
        self.assertEqual(self.alex_member.dues_mark_amount, 150, "marking again keeps the amount")
        self.run_action("action_server_mark_paid", self.alex_member)
        self.assertEqual((self.alex_member.dues_state, self.alex_member.paid_early), ("paid", False))
        self.assertFalse(self.alex_member.dues_mark_amount)
        self.assertEqual(self.alex_member.merch_line_ids.filtered("free").item_id, self.tee, "paid, but not early")

    def test_an_invoice_in_odoo_wins_over_the_mark(self):
        invoice = self.bill(self.alex)
        result = self.run_action("action_server_mark_paid_early", self.alex_member | self.sam_member)
        self.assertEqual((self.alex_member.dues_state, self.alex_member.paid_early), ("unpaid", False))
        self.assertIn("Alex Reed", result["params"]["message"])
        self.assertNotIn("Sam Reed", result["params"]["message"])
        self.pay(invoice, "2026-12-01")
        self.assertEqual((self.alex_member.dues_state, self.alex_member.paid_early), ("paid", True),
                         "the payment was entered late, but the player paid early")
        self.sam_member.dues_exempt = True
        self.assertEqual((self.sam_member.dues_state, self.sam_member.paid_early), ("exempt", False))

    # Merch ----------------------------------------------------------------

    def test_sizes_come_from_the_profile_until_ordered(self):
        line = self.alex_member.merch_line_ids.filtered(lambda line: line.item_id == self.hoodie)
        self.assertEqual((line.size, line.gear_name, line.size_missing), ("2XL", "Reedy", False))
        line.action_mark_ordered()
        self.alex.rugby_size_hoodie = "s"
        self.assertEqual(line.size, "2XL")
        line.action_mark_received()
        self.assertTrue(line.date_received)
        missing = self.sam_member.merch_line_ids.filtered("size_missing")
        self.assertEqual(missing.item_id, self.hoodie)

    def test_changing_the_seasons_items(self):
        self.alex_member.merch_line_ids.filtered(lambda line: line.item_id == self.hoodie).action_mark_ordered()
        self.season.merch_item_ids = self.tee
        self.assertEqual(self.alex_member.merch_line_ids.item_id, self.hoodie | self.tee, "ordered items stay")
        self.assertEqual(self.sam_member.merch_line_ids.item_id, self.tee)

    # Seasons and people ---------------------------------------------------

    def test_only_one_current_season(self):
        new = self.env["rugby.membership.season"].create(
            {"name": "Test 2027-2028", "date_start": "2027-08-01", "date_end": "2028-07-31", "is_current": True})
        self.assertFalse(self.season.is_current)
        self.assertFalse(self.alex.rugby_current_membership_id)
        new.action_add_active_players()
        self.assertEqual(self.alex.rugby_current_membership_id.season_id, new)

    def test_adding_players_twice_adds_nobody_twice(self):
        self.season.action_add_active_players()
        self.assertEqual(self.season.player_count, 2)
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"), self.cr.savepoint():
            self.env["rugby.membership"].create({"season_id": self.season.id, "partner_id": self.alex.id})

    def test_same_first_and_last_name_is_flagged(self):
        self.assertFalse(self.alex.rugby_same_name_id, "a shared last name alone is fine")
        twin = self.env["res.partner"].create({"name": "alex reed", "rugby_status": "active"})
        self.assertEqual(twin.rugby_same_name_id, self.alex)

    # Attendance -----------------------------------------------------------

    def make_practice(self, day="2026-11-03", present=(), state="held"):
        practice = self.env["rugby.practice"].create({"team_id": self.team.id, "date": day})
        practice.line_ids.filtered(lambda line: line.partner_id in present).present = True
        practice.state = state
        return practice

    def make_match(self, attended=()):
        season = self.env["rugby.season"].create({"name": "Fall", "team_id": self.team.id})
        match = self.env["rugby.match"].create({
            "season_id": season.id, "opponent": "Naples", "kickoff": datetime(2026, 11, 14, 18, 0),
            "lineup_ids": [Command.create({"jersey_number": number, "player_id": player.id, "attended": player in attended})
                           for number, player in enumerate((self.alex, self.sam), 1)],
        })
        match.action_mark_played()
        return match

    def test_practice_form_lists_the_active_players(self):
        other_team = self.env["rugby.team"].create({"name": "Youth"})
        self.env["res.partner"].create([
            {"name": "Youth Player", "rugby_status": "active", "rugby_team_ids": [Command.set(other_team.ids)]},
            {"name": "Gone Player", "rugby_status": "inactive"},
        ])
        with Form(self.env["rugby.practice"]) as form:
            form.team_id = self.team
            form.date = "2026-11-10"
        self.assertEqual(form.record.line_ids.partner_id, self.alex | self.sam)
        self.assertFalse(form.record.present_count)

    def test_counts_and_last_seen(self):
        self.make_practice(present=self.alex)
        self.make_practice("2026-11-20", present=self.alex, state="planned")
        self.make_match(attended=self.alex)
        self.assertEqual((self.alex.rugby_practice_count, self.alex.rugby_match_count), (1, 1))
        self.assertEqual(self.alex.rugby_last_seen, date(2026, 11, 14))
        self.assertFalse(self.sam.rugby_last_seen)
        rows = self.env["rugby.attendance.report"].search([("team_id", "=", self.team.id)])
        self.assertEqual(len(rows), 4, "the planned practice isn't in the report")
        self.assertEqual(sum(rows.filtered(lambda row: row.partner_id == self.alex).mapped("present")), 2)

    def test_export(self):
        self.make_practice(present=self.alex)
        self.make_practice("2026-11-05", state="cancelled")
        self.make_match(attended=self.alex | self.sam)
        export = self.env["rugby.attendance.export"].create(
            {"team_id": self.team.id, "date_from": "2026-11-01", "date_to": "2026-11-30"})
        action = export.action_export()
        self.assertIn(f"/{export.id}/file", action["url"])
        sheet = load_workbook(io.BytesIO(export.file.content), data_only=True).active
        rows = [[cell.value for cell in row] for row in sheet.iter_rows()]
        self.assertEqual(rows[1][4:], ["Practice", "Practice", "Naples"])
        self.assertEqual(rows[2], ["Alex Reed", "", 2, 1, "y", "CNCLD", "y"])
        self.assertEqual(rows[3], ["Sam Reed", "", 1, 0.5, "n", "CNCLD", "y"])
        self.assertEqual(rows[5], ["Headcount", None, None, None, 1, "CNCLD", 2])
        export.date_from, export.date_to = "2020-01-01", "2020-02-01"
        with self.assertRaises(UserError):
            export.action_export()

    # Rights ---------------------------------------------------------------

    def test_a_coach_sees_the_dues_status_but_not_the_invoices(self):
        coach = new_test_user(self.env, "rugby_coach", groups="base.group_user,base.group_partner_manager")
        self.pay(self.bill(self.alex), "2026-09-20")
        member = self.alex_member.with_user(coach)
        self.assertEqual(member.dues_state, "paid")
        self.assertNotIn("dues_invoice_ids", member.fields_get())
        practice = self.env["rugby.practice"].with_user(coach).create({"team_id": self.team.id, "date": "2026-11-12"})
        practice.action_everyone()
        practice.action_held()
        self.assertEqual(self.alex.rugby_practice_count, 1)

    def test_portal_users_cannot_read_player_records(self):
        portal = new_test_user(self.env, "rugby_portal", groups="base.group_portal")
        fields = portal.partner_id.with_user(portal).fields_get()
        self.assertFalse([name for name in fields if name.startswith(("rugby_", "usa_rugby"))])
