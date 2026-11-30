from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "pegote")
class TestSetup(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente", groups="pegote_art.group_pegote_agent")
        cls.admin = new_test_user(cls.env, login="pegote_admin", groups="pegote_art.group_pegote_admin")

    def test_standard_apps_installed(self):
        names = ["sale_management", "crm", "account", "l10n_es", "mail"]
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

    def test_agent_rights(self):
        self.assertTrue(self.agent.has_group("sales_team.group_sale_salesman_all_leads"))
        self.assertTrue(self.agent.has_group("account.group_account_invoice"))
        self.assertFalse(self.agent.has_group("sales_team.group_sale_manager"))
        self.assertFalse(self.agent.has_group("pegote_art.group_pegote_admin"))

    def test_admin_rights(self):
        self.assertTrue(self.admin.has_group("pegote_art.group_pegote_agent"))
        self.assertTrue(self.admin.has_group("sales_team.group_sale_manager"))
