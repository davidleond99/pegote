from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class PegoteEscenario(models.Model):
    """Guion de cliente para repetir una prueba con el mismo motor (P3.2)."""

    _name = "pegote.escenario"
    _description = "Escenario del simulador"
    _order = "sequence, id"

    _name_unique = models.Constraint("UNIQUE(name)", "Ya hay un escenario con ese nombre.")

    name = fields.Char(string="Nombre", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    line_ids = fields.One2many("pegote.escenario.linea", "escenario_id", string="Mensajes del cliente", copy=True)

    def action_play(self):
        """Pasa cada frase del cliente por la misma puerta que el formulario."""
        self.ensure_one()
        start = self.start_play(self.env.context.get("pegote_conversation_id"))
        conversation = self.env["pegote.conversacion"].browse(start["conversation_id"])
        for line in start["lines"]:
            conversation.post_customer_text(line)
        return conversation._action_open()

    def start_play(self, conversation_id=False):
        """Prepara la prueba y devuelve sus frases. El simulador las envía de una en una.

        Así cada frase se ve al momento y el asistente aparece escribiendo, en vez
        de esperar a todas las respuestas con la pantalla parada.
        """
        self.ensure_one()
        lines = self.line_ids.mapped("body")
        if not lines:
            raise UserError(self.env._("Este escenario no tiene mensajes del cliente."))
        conversation = self.with_context(pegote_conversation_id=conversation_id)._conversation_for_play()
        conversation.write({"name": self.name, "scenario_id": self.id, "draft_body": False})
        return {"conversation_id": conversation.id, "lines": lines}

    def _conversation_for_play(self):
        """Reutiliza la prueba abierta si sigue vacía. Si ya tiene mensajes, abre otra."""
        conversation_id = self.env.context.get("pegote_conversation_id")
        conversation = (
            self.env["pegote.conversacion"].browse(conversation_id).exists()
            if conversation_id
            else self.env["pegote.conversacion"]
        )
        if conversation and not conversation.message_ids and not (conversation.draft_body or "").strip():
            return conversation
        return self.env["pegote.conversacion"].create({})


class PegoteEscenarioLinea(models.Model):
    """Una frase del cliente dentro de un escenario, en el orden en que se envía."""

    _name = "pegote.escenario.linea"
    _description = "Frase de un escenario"
    _order = "sequence, id"

    escenario_id = fields.Many2one("pegote.escenario", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    body = fields.Text(string="Mensaje del cliente", required=True)

    @api.constrains("body")
    def _check_body(self):
        for line in self:
            if line.body and not line.body.strip():
                raise ValidationError(self.env._("El mensaje del cliente no puede estar vacío."))
