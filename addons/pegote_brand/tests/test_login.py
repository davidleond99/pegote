"""Un solo acceso, el del equipo, en /equipo. El cliente no tiene cuenta (decisión del 2026-12-10)."""

from urllib.parse import parse_qs, urlparse

from odoo import http
from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install", "pegote")
class TestLogin(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.team = new_test_user(cls.env, login="equipo_login", groups="base.group_user")
        # Odoo aún deja crear usuarios de portal (p. ej. «Conceder acceso al portal»): no entran.
        cls.portal = new_test_user(cls.env, login="portal_login", groups="base.group_portal")

    def setUp(self):
        super().setUp()
        # Sesión anónima ligada a la BD de test, para poder enviar el formulario.
        self.authenticate(None, None)

    def login(self, path, user):
        response = self.url_open(
            path,
            data={"login": user.login, "password": user.login, "csrf_token": http.Request.csrf_token(self)},
        )
        response.raise_for_status()
        return response

    def assertLoggedOut(self):
        response = self.url_open("/odoo", allow_redirects=False)
        self.assertIn(response.status_code, (302, 303))
        self.assertEqual(urlparse(response.headers["Location"]).path, "/equipo")

    def test_team_page(self):
        response = self.url_open("/equipo")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Entra al taller", response.text)
        self.assertIn('action="/equipo"', response.text)
        self.assertNotIn("/web/signup", response.text)
        self.assertNotIn("Entra como cliente", response.text)

    def test_web_login_goes_to_team_login(self):
        response = self.url_open("/web/login?redirect=/odoo/sales", allow_redirects=False)
        self.assertEqual(response.status_code, 303)
        location = urlparse(response.headers["Location"])
        self.assertEqual(location.path, "/equipo")
        self.assertEqual(parse_qs(location.query)["redirect"], ["/odoo/sales"])

    def test_no_signup(self):
        self.assertEqual(self.env["ir.config_parameter"].sudo().get_param("auth_signup.invitation_scope"), "b2b")
        self.assertEqual(self.url_open("/web/signup", allow_redirects=False).status_code, 404)

    def test_no_passkeys(self):
        text = self.url_open("/equipo").text.lower()
        self.assertNotIn("passkey", text)
        self.assertNotIn("llave de acceso", text)

    def test_team_logs_in(self):
        response = self.login("/equipo", self.team)
        self.assertEqual(urlparse(response.url).path, "/odoo")

    def test_team_logs_in_by_web_login_form(self):
        """Un formulario antiguo que envía a /web/login sigue funcionando para el equipo."""
        response = self.login("/web/login", self.team)
        self.assertEqual(urlparse(response.url).path, "/odoo")

    def test_portal_user_rejected(self):
        for path in ("/equipo", "/web/login"):
            with self.subTest(path=path):
                self.authenticate(None, None)  # el rechazo anterior cerró la sesión (y su token CSRF)
                response = self.login(path, self.portal)
                self.assertEqual(urlparse(response.url).path, "/equipo")
                self.assertIn("solo para el equipo", response.text)
                self.assertLoggedOut()

    def test_backoffice_without_session_goes_to_team_login(self):
        response = self.url_open("/odoo/action-pegote_art.action_pegote_orders", allow_redirects=False)
        location = urlparse(response.headers["Location"])
        self.assertEqual(location.path, "/equipo")
        self.assertIn("action-pegote_art.action_pegote_orders", parse_qs(location.query)["redirect"][0])

    def test_root_without_session_goes_to_team_login(self):
        self.assertEqual(urlparse(self.url_open("/").url).path, "/equipo")
