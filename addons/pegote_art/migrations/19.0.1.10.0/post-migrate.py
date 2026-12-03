from odoo import SUPERUSER_ID, api

from odoo.addons.pegote_art import _setup_pegote_prices


def migrate(cr, version):
    """P1.8: precios con IVA incluido y el IVA de venta en los productos de Pegote ya instalados."""
    _setup_pegote_prices(api.Environment(cr, SUPERUSER_ID, {}))
