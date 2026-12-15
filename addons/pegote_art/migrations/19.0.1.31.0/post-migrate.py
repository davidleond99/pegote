import logging

import psycopg2

from odoo import SUPERUSER_ID, api
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

DEMO_LOGINS = ("agente", "gestor")


def migrate(cr, version):
    """Solo queda «admin» (David, 2026-12-15): Odoo Enterprise cobra por usuario interno.

    Se borran los usuarios de prueba «agente» y «gestor». Si alguno tiene registros que
    impiden borrarlo, se archiva: un usuario archivado no cuenta para la suscripción.
    Los roles Agente y Administrador los quita la propia actualización (sus xmlid ya no existen).
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    users = env["res.users"].with_context(active_test=False).search([("login", "in", DEMO_LOGINS)])
    for user in users:
        login = user.login
        try:
            with cr.savepoint():
                user.unlink()
            _logger.info("Usuario de prueba «%s» borrado.", login)
        except (psycopg2.Error, UserError, ValidationError):
            user.active = False
            _logger.warning("Usuario de prueba «%s» archivado: no se puede borrar.", login, exc_info=True)
