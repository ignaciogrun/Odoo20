from . import models, wizard


def post_init_hook(env):
    """Start from what the Season Tracker already knows."""
    # Player stats already count everyone on a played team sheet as having played.
    lines = env["rugby.match.player"].search([("match_state", "=", "played")])
    lines.attended = True
    # People tagged as players or listed on a team sheet become players.
    tag = env.ref("rugby_season_tracker.partner_category_player", raise_if_not_found=False)
    players = env["rugby.match.player"].search([]).player_id
    if tag:
        players |= env["res.partner"].search([("category_id", "in", tag.ids), ("is_company", "=", False)])
    players.filtered(lambda partner: not partner.rugby_status).rugby_status = "active"
