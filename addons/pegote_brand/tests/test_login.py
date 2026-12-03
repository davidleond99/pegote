"""Dos accesos sobre la misma base de datos: clientes en /web/login y equipo en /equipo."""

from urllib.parse import parse_qs, urlparse

from odoo import http
from odoo.tests import HttpCase, new_test_user, tagged


@tagged("post_install", "-at_install", "pegote")
class TestLogin(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.team = new_test_user(cls.env, login="equipo_login", groups="base.group_user")
        cls.client = new_test_user(cls.env, login="cliente_login", groups="base.group_portal")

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
        self.assertIn('href="/web/login"', response.text)  # enlace al acceso de clientes

    def test_client_page(self):
        response = self.url_open("/web/login")
        self.assertIn("tu hobby", response.text)
        self.assertIn('action="/web/login"', response.text)
        self.assertNotIn("Entra al taller", response.text)

    def test_no_passkeys(self):
        for path in ("/web/login", "/equipo"):
            text = self.url_open(path).text.lower()
            self.assertNotIn("passkey", text, path)
            self.assertNotIn("llave de acceso", text, path)

    def test_team_logs_in_by_team_login(self):
        response = self.login("/equipo", self.team)
        self.assertEqual(urlparse(response.url).path, "/odoo")

    def test_client_logs_in_by_client_login(self):
        response = self.login("/web/login", self.client)
        self.assertEqual(urlparse(response.url).path, "/my")

    def test_client_rejected_by_team_login(self):
        response = self.login("/equipo", self.client)
        self.assertEqual(urlparse(response.url).path, "/equipo")
        self.assertIn("solo para el equipo", response.text)
        self.assertLoggedOut()

    def test_team_sent_to_team_login(self):
        response = self.login("/web/login", self.team)
        url = urlparse(response.url)
        self.assertEqual(url.path, "/equipo")
        self.assertEqual(parse_qs(url.query)["login"], [self.team.login])
        self.assertIn("Eres del equipo", response.text)
        self.assertLoggedOut()

    def test_backoffice_without_session_goes_to_team_login(self):
        response = self.url_open("/odoo/action-pegote_art.action_pegote_orders", allow_redirects=False)
        location = urlparse(response.headers["Location"])
        self.assertEqual(location.path, "/equipo")
        self.assertIn("action-pegote_art.action_pegote_orders", parse_qs(location.query)["redirect"][0])

    def test_root_without_session_goes_to_client_login(self):
        response = self.url_open("/", allow_redirects=False)
        self.assertEqual(urlparse(response.headers["Location"]).path, "/web/login")
