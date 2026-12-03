from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "pegote")
class TestSetup(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente", groups="pegote_art.group_pegote_agent")
        cls.admin = new_test_user(cls.env, login="pegote_admin", groups="pegote_art.group_pegote_admin")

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

    def test_agent_rights(self):
        self.assertTrue(self.agent.has_group("sales_team.group_sale_salesman_all_leads"))
        self.assertTrue(self.agent.has_group("account.group_account_invoice"))
        self.assertFalse(self.agent.has_group("sales_team.group_sale_manager"))
        self.assertFalse(self.agent.has_group("pegote_art.group_pegote_admin"))

    def test_admin_rights(self):
        self.assertTrue(self.admin.has_group("pegote_art.group_pegote_agent"))
        self.assertTrue(self.admin.has_group("sales_team.group_sale_manager"))


@tagged("post_install", "-at_install", "pegote")
class TestSpanishOnlySite(HttpCase):
    def test_login_in_spanish_whatever_the_browser(self):
        for accept_language in ("en-US,en;q=0.9", "fr-FR", "es-ES"):
            with self.subTest(accept_language=accept_language):
                self.authenticate(None, None)
                page = self.url_open("/web/login", headers={"Accept-Language": accept_language}).text
                self.assertIn("Contraseña", page)
                self.assertNotIn("Password", page)
