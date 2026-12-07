from odoo import SUPERUSER_ID, api

OLD_STYLE = (
    "No hacemos fondos figurativos: ni paisajes, ni edificios, ni estadios, ni escenas. "
    "El fondo es siempre de colores. Si piden un fondo con dibujos, se explica y se ofrecen colores. "
    "Lo que se puede incorporar y lo que no sale del catálogo de temáticas."
)
NEW_STYLE = (
    "No hacemos fondos figurativos: ni paisajes, ni edificios, ni estadios, ni escenas. "
    "El fondo es siempre de colores. Si piden un fondo con dibujos, o una temática que no está hecha, "
    "se explica y lo ve una persona del equipo. Lo que se puede incorporar y lo que no sale del catálogo de temáticas."
)


def migrate(cr, version):
    """P3.5: el límite de estilo dice que una temática nueva o un fondo con dibujos lo ve una persona.

    Solo si nadie ha cambiado el texto que se instaló en P3.4.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    article = env.ref("pegote_art.conocimiento_estilo", raise_if_not_found=False)
    if article and article.body == OLD_STYLE:
        article.body = NEW_STYLE
