from odoo import SUPERUSER_ID, api

from odoo.addons.pegote_brand.brand_defaults import apply_taller_brand


def migrate(cr, version):
    """Sistema Modernist → sistema Taller en bases de datos ya instaladas (datos `noupdate`)."""
    if not version:
        return
    apply_taller_brand(api.Environment(cr, SUPERUSER_ID, {}))
