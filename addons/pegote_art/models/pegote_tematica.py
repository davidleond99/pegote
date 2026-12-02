from odoo import fields, models


class PegoteTematica(models.Model):
    """Temática (deporte o diseño) de un Pegote.

    Mínimo para enlazarla desde el pedido (P1.1). La imagen de referencia y los
    elementos permitidos o prohibidos llegan con el catálogo (P1.3).
    """

    _name = "pegote.tematica"
    _description = "Temática de Pegote"
    _order = "sequence, name"

    name = fields.Char(string="Temática", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    _name_unique = models.Constraint("UNIQUE(name)", "Ya existe una temática con ese nombre.")
