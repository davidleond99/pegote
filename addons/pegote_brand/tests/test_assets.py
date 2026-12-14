import re
from pathlib import Path

from odoo.modules import get_module_path
from odoo.tests import TransactionCase, tagged

# Paquetes con SCSS de pegote_brand (o que leen sus variables), en claro y en oscuro.
BUNDLES = (
    "web.assets_web",
    "web.assets_web_dark",
    "web.assets_frontend",
    "web.report_assets_common",
    "portal.assets_chatter_style",
)

# Fondos: solo --pg-fondo, --pg-superficie y --pg-hundido (DISENO.md → «Fondos»).
RAW_BACKGROUND = re.compile(r"background(?:-color)?\s*:\s*var\(--pg-(?:papel|lienzo)\)")


@tagged("post_install", "-at_install", "pegote")
class TestAssets(TransactionCase):
    """Los estilos compilan: un error de SCSS deja la app con el aviso «Error de estilo»."""

    def test_scss_bundles_compile(self):
        for name in BUNDLES:
            with self.subTest(bundle=name):
                bundle = self.env["ir.qweb"]._get_asset_bundle(name, js=False)
                bundle.preprocess_css()
                self.assertFalse(bundle.css_errors, f"{name}: {bundle.css_errors}")

    def test_backgrounds_use_paper_tokens(self):
        """Ningún fondo usa Papel o Lienzo directamente: así el blanco se cambia en tokens.scss."""
        offenders = []
        for module in ("pegote_brand", "pegote_art"):
            root = Path(get_module_path(module)) / "static" / "src"
            for path in root.rglob("*.scss"):
                for number, line in enumerate(path.read_text().splitlines(), 1):
                    if RAW_BACKGROUND.search(line):
                        offenders.append(f"{module}/{path.relative_to(root)}:{number}")
        self.assertFalse(offenders, "Usa --pg-fondo, --pg-superficie o --pg-hundido")

    def test_loading_indicator_is_the_pegote_one(self):
        """«Cargando…» con el sello en el centro, no el «Loading» de Odoo abajo a la derecha."""
        bundle = self.env["ir.qweb"]._get_asset_bundle("web.assets_backend", css=False)
        urls = [entry["url"] for entry in bundle.files]
        override = "/pegote_brand/static/src/xml/loading_indicator.xml"
        self.assertIn(override, urls)
        self.assertGreater(
            urls.index(override), urls.index("/web/static/src/webclient/loading_indicator/loading_indicator.xml")
        )
        template = (Path(get_module_path("pegote_brand")) / "static/src/xml/loading_indicator.xml").read_text()
        self.assertIn("Cargando…", template)
        self.assertIn("pg-loading", template)
        self.assertNotIn(">Loading", template)
