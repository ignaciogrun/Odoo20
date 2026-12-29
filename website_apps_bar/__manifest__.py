{
    "name": "Website: Apps Bar",
    "summary": "Replace the website's purple corner arrow with a labeled bar for signed-in staff, and make Odoo's menu bar navy",
    "description": """
Odoo shows signed-in staff a small purple arrow in the corner of the website,
which is easy to miss and has no label. This module replaces it with a bar at
the top of every page: "Club Apps" lists the person's apps, starting with
"All Apps" for the home screen, and "Edit This Page" is there for people who
may edit the website. Visitors and players without staff access do not see the
bar. The menu bar inside the apps gets the same navy. Uninstalling the module
puts the arrow and the purple back.
""",
    "version": "20.0.1.2.0",
    "category": "Website/Website",
    "author": "Ignacio Grunwaldt",
    "license": "LGPL-3",
    # jto_home_menu: "All Apps" opens its home screen.
    "depends": ["website", "jto_home_menu"],
    "data": [
        "views/website_templates.xml",
    ],
    "assets": {
        # First, because Odoo's own values only apply where none is set yet.
        "web._assets_primary_variables": [
            ("prepend", "website_apps_bar/static/src/scss/club_colors.variables.scss"),
        ],
        "web.assets_frontend": [
            "website_apps_bar/static/src/scss/apps_bar.scss",
        ],
    },
    "installable": True,
    "application": False,
}
