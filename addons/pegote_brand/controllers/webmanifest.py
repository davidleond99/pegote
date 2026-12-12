from odoo.addons.web.controllers.webmanifest import WebManifest

# Fondo blanco del sistema Taller (tokens.scss: --pg-fondo), igual que la barra del backend.
BRAND_COLOR = "#ffffff"
ICON_SIZES = ("192x192", "512x512")


class PegoteWebManifest(WebManifest):
    """Manifiesto de la app instalable (PWA) con la marca de Pegote."""

    def _get_webmanifest(self):
        manifest = super()._get_webmanifest()
        manifest.update(
            {
                "background_color": BRAND_COLOR,
                "theme_color": BRAND_COLOR,
                "icons": [
                    {
                        "src": f"/pegote_brand/static/img/icon-{size.split('x')[0]}.png",
                        "sizes": size,
                        "type": "image/png",
                    }
                    for size in ICON_SIZES
                ],
            }
        )
        return manifest

    def _icon_path(self):
        return "pegote_brand/static/img/icon-192.png"
