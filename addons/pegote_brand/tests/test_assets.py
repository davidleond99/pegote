from odoo.tests import TransactionCase, tagged

# Paquetes con SCSS de pegote_brand (o que leen sus variables), en claro y en oscuro.
BUNDLES = (
    "web.assets_web",
    "web.assets_web_dark",
    "web.assets_frontend",
    "web.report_assets_common",
    "portal.assets_chatter_style",
)


@tagged("post_install", "-at_install", "pegote")
class TestAssets(TransactionCase):
    """Los estilos compilan: un error de SCSS deja la app con el aviso «Error de estilo»."""

    def test_scss_bundles_compile(self):
        for name in BUNDLES:
            with self.subTest(bundle=name):
                bundle = self.env["ir.qweb"]._get_asset_bundle(name, js=False)
                bundle.preprocess_css()
                self.assertFalse(bundle.css_errors, f"{name}: {bundle.css_errors}")
