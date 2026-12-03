from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install", "pegote")
class TestBackoffice(HttpCase):
    """El equipo de Pegote entra directo a Pegote y solo ve la app «Pegote»."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_bo", groups="pegote_art.group_pegote_agent")
        cls.admin = new_test_user(cls.env, login="pegote_admin_bo", groups="pegote_art.group_pegote_admin")
        cls.technical = new_test_user(
            cls.env, login="pegote_tecnico_bo", groups="base.group_system,pegote_art.group_pegote_admin"
        )
        cls.home_action = cls.env.ref("pegote_art.action_pegote_orders")

    def _apps(self, user):
        menus = self.env["ir.ui.menu"].with_user(user).load_web_menus(False)
        return {menus[menu_id]["name"] for menu_id in menus["root"]["children"]}

    def test_team_only_sees_pegote(self):
        pegote = self.env.ref("pegote_art.menu_pegote_root").name
        self.assertEqual(self._apps(self.agent), {pegote})
        self.assertEqual(self._apps(self.admin), {pegote})

    def test_technical_user_keeps_odoo_apps(self):
        apps = self._apps(self.technical)
        self.assertIn(self.env.ref("account.menu_finance").name, apps)
        self.assertIn(self.env.ref("base.menu_administration").name, apps)

    def _home_action_id(self, user):
        self.authenticate(user.login, user.login)
        return self.make_jsonrpc_request("/web/session/get_session_info")["home_action_id"]

    def test_team_lands_on_pegote(self):
        self.assertEqual(self._home_action_id(self.agent), self.home_action.id)
        self.assertEqual(self._home_action_id(self.admin), self.home_action.id)

    def test_own_home_action_wins(self):
        own = self.env.ref("pegote_art.action_pegote_tematica")
        self.admin.action_id = own.id
        self.assertEqual(self._home_action_id(self.admin), own.id)
