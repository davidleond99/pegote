"""Marca blanca interna: el backend que usa el equipo de Pegote no muestra "Odoo"."""

from odoo.tests import HttpCase, new_test_user, tagged

from .test_marca_blanca import odoo_mentions

# Vino del sistema Taller (#a3161f) en el botón primario.
ACCENT_RGB = "rgb(163, 22, 31)"

# Comprobaciones en el navegador sobre el cliente web ya cargado.
BACKEND_JS = """
const { ErrorDialog, ClientErrorDialog, NetworkErrorDialog } =
    odoo.loader.modules.get("@web/core/errors/error_dialogs");
const { Dialog } = odoo.loader.modules.get("@web/core/dialog/dialog");
const { registry } = odoo.loader.modules.get("@web/core/registry");
const problems = [];
const titles = [ErrorDialog.title, ClientErrorDialog.title, NetworkErrorDialog.title,
                Dialog.defaultProps.title, document.title];
for (const title of titles) {
    if (/odoo/i.test(String(title))) problems.push(`título: ${title}`);
}
const userMenu = registry.category("user_menuitems");
for (const key of ["support", "odoo_account", "im_status"]) {
    if (userMenu.contains(key)) problems.push(`menú de usuario: ${key}`);
}
const btn = document.createElement("button");
btn.className = "btn btn-primary";
document.body.appendChild(btn);
const color = getComputedStyle(btn).backgroundColor;
btn.remove();
if (color !== "%(accent)s") problems.push(`color primario: ${color}`);
// Barra lateral del sistema Taller (static/src/webclient/sidebar), con el sello y «pegote».
const sidebar = document.querySelector(".pg-sidebar");
const wordmark = sidebar && sidebar.querySelector(".pg-wordmark");
if (!sidebar || !sidebar.querySelector(".pg-sello") || !wordmark || wordmark.textContent !== "pegote") {
    problems.push("barra lateral sin la marca de Pegote");
}
if (sidebar && /odoo/i.test(sidebar.textContent)) problems.push(`barra lateral: ${sidebar.textContent}`);
// Barra superior (js/systray.js): solo Actividades y el menú de usuario.
const systray = registry.category("systray");
for (const key of ["mail.messaging_menu", "SwitchCompanyMenu", "PromoteStudioSystrayItem"]) {
    if (systray.contains(key)) problems.push(`barra superior: ${key}`);
}
for (const key of ["mail.activity_menu", "web.user_menu"]) {
    if (!systray.contains(key)) problems.push(`barra superior sin ${key}`);
}
// Estados vacíos: el sello de Pegote en lugar de la carita y la carpeta de Odoo.
const empty = document.createElement("div");
empty.className = "o_view_nocontent";
empty.innerHTML = '<div class="o_nocontent_help">' +
    '<p class="o_view_nocontent_smiling_face">Vacío</p>' +
    '<p class="o_view_nocontent_neutral_face">Vacío</p>' +
    '<p class="o_view_nocontent_empty_folder">Vacío</p></div>';
document.body.appendChild(empty);
for (const p of empty.querySelectorAll("p")) {
    const image = getComputedStyle(p, "::before").backgroundImage;
    if (!image.includes("/pegote_brand/static/img/logo.png")) {
        problems.push(`estado vacío ${p.className}: ${image}`);
    }
}
empty.remove();
if (problems.length) {
    console.error("Odoo visible en el backend: " + problems.join(" | "));
} else {
    console.log("test successful");
}
""" % {"accent": ACCENT_RGB}

# Portal (assets_frontend): aviso de sesión caducada y color primario.
FRONTEND_JS = """
const { registry } = odoo.loader.modules.get("@web/core/registry");
const problems = [];
const expired = registry.category("error_notifications").get("odoo.http.SessionExpiredException");
for (const text of [expired.title, expired.message]) {
    if (/odoo/i.test(String(text))) problems.push(`sesión caducada: ${text}`);
}
const btn = document.querySelector(".btn-primary");
const color = btn && getComputedStyle(btn).backgroundColor;
if (color !== "%(accent)s") problems.push(`color primario: ${color}`);
if (problems.length) {
    console.error("Odoo visible en el portal: " + problems.join(" | "));
} else {
    console.log("test successful");
}
""" % {"accent": ACCENT_RGB}


@tagged("post_install", "-at_install", "pegote", "marca_blanca")
class TestMarcaBlancaInterna(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(
            cls.env,
            login="agente_interno",
            password="agente_interno",
            groups="base.group_user",
            name="Agente Interno",
            lang="es_ES",
        )

    def setUp(self):
        super().setUp()
        # Sesión anónima ligada a la BD de test (si no, sale el selector de BD).
        self.authenticate(None, None)

    def test_webclient_head(self):
        self.authenticate("agente_interno", "agente_interno")
        response = self.url_open("/odoo")
        self.assertEqual(response.status_code, 200)
        page = response.text
        self.assertIn("<title>Pegote Art</title>", page)
        self.assertIn("/pegote_brand/static/img/favicon.ico", page)
        self.assertIn("/pegote_brand/static/img/icon-ios.png", page)
        self.assertIn('content="#f5efe6"', page)
        self.assertNotIn("odoo-icon", page)
        self.assertNotIn("#714B67", page)

    def test_webmanifest(self):
        manifest = self.url_open("/web/manifest.webmanifest").json()
        self.assertEqual(manifest["name"], "Pegote Art")
        self.assertEqual(manifest["theme_color"], "#f5efe6")
        self.assertTrue(manifest["icons"])
        for icon in manifest["icons"]:
            self.assertTrue(icon["src"].startswith("/pegote_brand/static/img/"), icon)
            self.assertEqual(self.url_open(icon["src"]).status_code, 200, icon["src"])

    def test_offline_page(self):
        response = self.url_open("/odoo/offline")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(odoo_mentions(response.text), odoo_mentions(response.text))

    def test_js_translations_es(self):
        """Los textos nuevos de los diálogos llegan traducidos al cliente web."""
        self.env["res.lang"]._activate_lang("es_ES")
        response = self.url_open("/web/webclient/translations?lang=es_ES&mods=pegote_brand")
        terms = response.json()["modules"]["pegote_brand"]["messages"]
        translated = {term["id"]: term["string"] for term in terms}
        self.assertEqual(translated.get("Session Expired"), "Sesión caducada")
        self.assertEqual(translated.get("Server Error"), "Error del servidor")

    def test_backend_js(self):
        self.browser_js("/odoo", BACKEND_JS, ready="odoo.isReady", login="agente_interno")

    def test_portal_js(self):
        self.browser_js("/web/login", FRONTEND_JS, ready="odoo.isReady")
