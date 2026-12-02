from base64 import b64encode

from markupsafe import escape

from odoo import models

# Valores de los tokens del rediseño (static/src/scss/tokens.scss): en un SVG generado no
# hay variables CSS. --pg-neutral-300 de fondo y --pg-text para la inicial.
AVATAR_BACKGROUND = "#d7d3d3"
AVATAR_INK = "#201e1d"


class AvatarMixin(models.AbstractModel):
    _inherit = "avatar.mixin"

    def _avatar_generate_svg(self):
        """Avatar con inicial en gris neutro, sin el color aleatorio de Odoo (sistema Modernist)."""
        initial = escape(self[self._avatar_name_field][0].upper())
        return b64encode(
            (
                '<?xml version="1.0" encoding="UTF-8" ?>'
                '<svg height="180" width="180" xmlns="http://www.w3.org/2000/svg">'
                f'<rect fill="{AVATAR_BACKGROUND}" height="180" width="180"/>'
                f'<text fill="{AVATAR_INK}" font-size="96" font-weight="800" text-anchor="middle" x="90" y="125" '
                f'font-family="Archivo, sans-serif">{initial}</text>'
                "</svg>"
            ).encode()
        )
