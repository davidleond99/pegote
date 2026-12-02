"""Valores de marca del sistema Taller en la empresa (los mismos que data/res_company_data.xml).

Ese XML es `noupdate`: en una base de datos ya instalada no se vuelve a cargar al
actualizar el módulo. La migración 19.0.1.5.0 llama a `apply_taller_brand` para pasar
del sistema Modernist al Taller: los colores solo se cambian si siguen siendo los
anteriores (no se pisa lo que el equipo haya cambiado a mano); el logo se sustituye
siempre, porque el anterior era un recorte provisional.
"""

import base64

from odoo.tools.misc import file_open

LOGO_PATH = "pegote_brand/static/img/logo.png"

# Campo → (valor Modernist anterior, valor Taller).
COMPANY_COLORS = {
    "primary_color": ("#ec3013", "#a3161f"),
    "secondary_color": ("#201e1d", "#2b2622"),
    "email_primary_color": ("#f3f2f2", "#ffffff"),
    "email_secondary_color": ("#ec3013", "#a3161f"),
}


def apply_taller_brand(env):
    """Colores y logo del sistema Taller en la empresa principal y en el autor de los mensajes."""
    company = env.ref("base.main_company")
    values = {
        field: new
        for field, (old, new) in COMPANY_COLORS.items()
        if not company[field] or company[field].lower() == old
    }
    with file_open(LOGO_PATH, "rb") as logo_file:
        logo = base64.b64encode(logo_file.read())
    values["logo"] = logo
    company.write(values)
    env.ref("base.partner_root").image_1920 = logo
