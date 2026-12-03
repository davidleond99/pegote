from odoo import models
from odoo.http import request

LIGHT = "light"


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    def color_scheme(self):
        """Siempre en claro: el sistema Taller no tiene modo oscuro.

        web_enterprise elige el oscuro por la cookie ``color_scheme`` (que su servicio JS fija
        según el sistema operativo) o por el ajuste del usuario, y sus variables pintan texto
        claro sobre la paleta clara de Pegote. La cookie se corrige aquí, en la misma respuesta,
        porque algunas vistas (gráficos) la leen al cargar el JS. Ver static/src/js/color_scheme.js.
        """
        if request and request.httprequest.cookies.get("color_scheme") != LIGHT:
            request.future_response.set_cookie("color_scheme", LIGHT)
        return LIGHT
