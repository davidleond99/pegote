"""Contacto de un ID de Instagram (P4.4).

El aviso de Meta trae el identificador, no el nombre. El contacto nace como
«Cliente» para que el asistente pregunte el nombre de verdad. El mismo
identificador vuelve siempre al mismo contacto, y de ahí salen la conversación
y el pedido.
"""

from psycopg2 import IntegrityError

from odoo import fields, models
from odoo.tools import mute_logger


class ResPartner(models.Model):
    _inherit = "res.partner"

    _pegote_instagram_user_id_unique = models.Constraint(
        "UNIQUE(pegote_instagram_user_id)",
        "Ese ID de Instagram ya está vinculado a otro contacto.",
    )

    pegote_instagram_user_id = fields.Char(string="ID de Instagram", copy=False)

    def _pegote_for_instagram(self, sender_id):
        """El contacto de ese ID. Lo crea si todavía no existe."""
        sender_id = (sender_id or "").strip()
        if not sender_id:
            return self.browse()
        partners = self.sudo()
        partner = partners.search([("pegote_instagram_user_id", "=", sender_id)], limit=1)
        if partner:
            return partner
        try:
            with mute_logger("odoo.sql_db"), self.env.cr.savepoint():
                return partners.create(
                    {
                        "name": self.env._("Cliente"),
                        "pegote_instagram_user_id": sender_id,
                    }
                )
        except IntegrityError:
            partner = partners.search([("pegote_instagram_user_id", "=", sender_id)], limit=1)
            if partner:
                return partner
            raise
