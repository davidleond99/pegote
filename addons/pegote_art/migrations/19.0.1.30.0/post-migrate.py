import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """El asistente no da por guardado lo que no ha guardado una herramienta (Alberto, 2026-12-13).

    Las reglas fijas van dentro de la versión publicada: se publica otra con la regla nueva.
    Si el borrador tiene cambios sin publicar, no se publican por su cuenta: la regla entra
    cuando el equipo publique.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    prompt = env.ref("pegote_art.prompt_pegote", raise_if_not_found=False)
    if not prompt or not prompt.published_version_id:
        return
    if prompt._draft_differs():
        _logger.warning("Asistente: el borrador tiene cambios sin publicar; la regla nueva entra al publicar.")
        return
    prompt.with_context(pegote_prompt_bootstrap=True)._publish()
