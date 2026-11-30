import re

from odoo import models

# "Powered by <a href="...odoo.com...">Odoo</a>" en cualquier idioma: el texto previo
# dentro del mismo nodo y el enlace a odoo.com.
ODOO_PROMO_RE = re.compile(r"[^<>]*<a\b[^>]*odoo\.com[^>]*>\s*Odoo\s*</a>", re.IGNORECASE)


def strip_odoo_promo(html):
    return ODOO_PROMO_RE.sub("", html) if html and "odoo.com" in html else html


class MailTemplate(models.Model):
    _inherit = "mail.template"

    def _render_field(self, field, res_ids, *args, **kwargs):
        """Quita la promoción de Odoo del cuerpo renderizado.

        Varias plantillas estándar (auth_signup) llevan "Powered by Odoo" dentro de
        `body_html`, no en un layout. Se limpia al renderizar para que sobreviva a
        actualizaciones de módulos y recargas de traducciones.
        """
        results = super()._render_field(field, res_ids, *args, **kwargs)
        if field == "body_html":
            results = {res_id: strip_odoo_promo(body) for res_id, body in results.items()}
        return results
