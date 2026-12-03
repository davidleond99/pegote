from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """P2.7: las fotos que ya había pasan a llamarse con el ID del pedido."""
    api.Environment(cr, SUPERUSER_ID, {})["pegote.monigote"].search([])._name_photos()
