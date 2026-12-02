from base64 import b64encode

from markupsafe import escape

from odoo import models

# Valores de los tokens del sistema Taller (static/src/scss/tokens.scss): en un SVG generado
# no hay variables CSS. --pg-arena de fondo y --pg-tinta para la inicial.
AVATAR_BACKGROUND = "#ebe2d6"
AVATAR_INK = "#2b2622"


class AvatarMixin(models.AbstractModel):
    _inherit = "avatar.mixin"

    def _avatar_generate_svg(self):
        """Avatar con inicial sobre Arena, sin el color aleatorio de Odoo (sistema Taller)."""
        initial = escape(self[self._avatar_name_field][0].upper())
        return b64encode(
            (
                '<?xml version="1.0" encoding="UTF-8" ?>'
                '<svg height="180" width="180" xmlns="http://www.w3.org/2000/svg">'
                f'<rect fill="{AVATAR_BACKGROUND}" height="180" width="180"/>'
                f'<text fill="{AVATAR_INK}" font-size="96" font-weight="800" text-anchor="middle" x="90" y="125" '
                f'font-family="Nunito, sans-serif">{initial}</text>'
                "</svg>"
            ).encode()
        )
