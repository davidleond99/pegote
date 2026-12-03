from lxml import etree

from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install", "pegote")
class TestColorScheme(HttpCase):
    """Siempre en claro: ni el sistema operativo ni el ajuste del usuario activan el oscuro."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login="tema_oscuro", groups="base.group_user")
        cls.user.res_users_settings_id.color_scheme = "dark"

    def test_backend_always_light(self):
        self.authenticate(self.user.login, self.user.login)
        self.opener.cookies.set("color_scheme", "dark")
        response = self.url_open("/odoo")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("web.assets_web_dark", response.text)
        self.assertEqual(response.cookies.get("color_scheme"), "light")

    def test_no_theme_choice_in_preferences(self):
        for xmlid in ("base.view_users_form_simple_modif", "base.view_users_form"):
            arch = self.env["res.users"].get_view(self.env.ref(xmlid).id)["arch"]
            for node in etree.fromstring(arch).iter("field"):
                if node.get("name") == "color_scheme":
                    self.assertIn(node.get("invisible"), ("1", "True"), xmlid)
