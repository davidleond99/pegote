from odoo import SUPERUSER_ID, api

from odoo.addons.pegote_art import _set_spanish_only


def migrate(cr, version):
    """P2.5: el sitio es solo en español."""
    _set_spanish_only(api.Environment(cr, SUPERUSER_ID, {}))
