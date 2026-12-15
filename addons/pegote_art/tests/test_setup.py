from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from .common import TEAM_GROUPS


@tagged("post_install", "-at_install", "pegote")
class TestSetup(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente", groups=TEAM_GROUPS)
        cls.admin = new_test_user(cls.env, login="pegote_admin", groups=TEAM_GROUPS)

    def test_standard_apps_installed(self):
        names = ["sale", "account", "l10n_es", "mail"]
        modules = self.env["ir.module.module"].search([("name", "in", names)])
        self.assertEqual(set(modules.mapped("state")), {"installed"})

    def test_company_config(self):
        company = self.env.ref("base.main_company")
        self.assertEqual(company.name, "Pegote Art")
        self.assertEqual(company.country_id, self.env.ref("base.es"))
        self.assertEqual(company.currency_id, self.env.ref("base.EUR"))
        self.assertEqual(company.chart_template, "es_pymes")
        self.assertEqual(company.tz, "Europe/Madrid")

    def test_spanish_language(self):
        self.assertTrue(self.env["res.lang"]._lang_get("es_ES").active)
        self.assertEqual(self.env.ref("base.user_admin").lang, "es_ES")
        self.assertEqual(self.env.ref("base.user_admin").tz, "Europe/Madrid")

    def test_spanish_only(self):
        """El sitio es solo en español: única lengua activa, también para usuarios técnicos."""
        self.assertEqual(self.env["res.lang"].get_installed(), [("es_ES", "Spanish / Español")])
        users = self.env["res.users"].with_context(active_test=False).search([])
        self.assertEqual(set(users.mapped("lang")), {"es_ES"})
        partner = self.env["res.partner"].with_context(lang="en_US").create({"name": "Cliente de Instagram"})
        self.assertEqual(partner.lang, "es_ES")

    def test_no_pegote_roles(self):
        """Sin roles propios: Odoo Enterprise cobra por usuario interno y solo existe «admin»."""
        for xmlid in ("pegote_art.group_pegote_agent", "pegote_art.group_pegote_admin"):
            self.assertFalse(self.env.ref(xmlid, raise_if_not_found=False), xmlid)
        for login in ("agente", "gestor"):
            self.assertFalse(
                self.env["res.users"].with_context(active_test=False).search_count([("login", "=", login)]),
                login,
            )

    def test_admin_rights(self):
        admin = self.env.ref("base.user_admin")
        for group in TEAM_GROUPS.split(","):
            self.assertTrue(admin.has_group(group), group)

    def test_team_reaches_pegote_portal_does_not(self):
        portal = new_test_user(self.env, login="pegote_portal_setup", groups="base.group_portal")
        self.assertTrue(self.env["pegote.semana"].with_user(self.agent).has_access("read"))
        self.assertFalse(self.env["pegote.semana"].with_user(portal).has_access("read"))


@tagged("post_install", "-at_install", "pegote")
class TestSpanishOnlySite(HttpCase):
    def test_login_in_spanish_whatever_the_browser(self):
        for accept_language in ("en-US,en;q=0.9", "fr-FR", "es-ES"):
            with self.subTest(accept_language=accept_language):
                self.authenticate(None, None)
                page = self.url_open("/web/login", headers={"Accept-Language": accept_language}).text
                self.assertIn("Contraseña", page)
                self.assertNotIn("Password", page)
