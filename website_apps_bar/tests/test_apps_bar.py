from lxml import html

from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestAppsBar(HttpCase):
    def bar_for(self, groups):
        if groups:
            new_test_user(self.env, "apps_bar_user", groups=groups)
            self.authenticate("apps_bar_user", "apps_bar_user")
        page = self.url_open("/")
        self.assertEqual(page.status_code, 200)
        return html.fromstring(page.text).xpath("//div[contains(@class, 'o_frontend_to_backend_nav')]")

    def test_visitor_sees_no_bar(self):
        self.assertFalse(self.bar_for(None))

    def test_portal_player_sees_no_bar(self):
        self.assertFalse(self.bar_for("base.group_portal"))

    def test_staff_sees_labeled_apps(self):
        [bar] = self.bar_for("base.group_user")
        self.assertIn("Club Apps", bar.text_content())
        self.assertNotIn("Edit This Page", bar.text_content())
        self.assertFalse(bar.xpath(".//*[contains(@class, 'o_frontend_to_backend_icon')]"))
        all_apps, *apps = bar.xpath(".//a[@role='menuitem']")
        self.assertEqual(all_apps.text_content().strip(), "All Apps")
        self.assertEqual(all_apps.get("href"), "/odoo/action-jto_home_menu.action_home_menu")
        self.assertTrue(apps)
        for app in apps:
            self.assertTrue(app.text_content().strip())
            self.assertRegex(app.get("href"), r"^/odoo/action-\d+$")
            self.assertEqual(self.url_open(app.find("img").get("src")).status_code, 200)

    def test_editor_sees_edit_button(self):
        [bar] = self.bar_for("base.group_user,website.group_website_designer")
        self.assertIn("Edit This Page", bar.text_content())
