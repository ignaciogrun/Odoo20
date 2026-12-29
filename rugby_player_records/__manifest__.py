{
    "name": "Player Records",
    "summary": "Player profiles, CIPP, dues status, merch and attendance for the Season Tracker",
    "description": """
Keeps everything the club knows about a player in one place, on their contact:
positions, experience, kit sizes and whether they are active. Each membership
season records who has registered with USA Rugby (CIPP), reads the dues status
from the invoices, and works out who paid early enough for free merch. Coaches
and managers take attendance at practices and matches, and export it as a
spreadsheet.
""",
    "version": "20.0.1.2.0",
    "category": "Marketing/Events",
    "sequence": 51,
    "author": "Ignacio Grunwaldt",
    "license": "LGPL-3",
    "depends": ["rugby_season_tracker", "account"],
    "external_dependencies": {"python": ["xlsxwriter"]},
    "data": [
        "security/ir.access.csv",
        "data/rugby_player_data.xml",
        "wizard/rugby_attendance_export_views.xml",
        "views/rugby_config_views.xml",
        "views/res_partner_views.xml",
        "views/rugby_merch_views.xml",
        "views/rugby_membership_views.xml",
        "views/rugby_practice_views.xml",
        "views/rugby_match_views.xml",
        "views/rugby_attendance_report_views.xml",
        "views/rugby_player_menus.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
}
