from odoo import fields, models
from odoo.exceptions import UserError


class PegoteEscenarioSave(models.TransientModel):
    """Pide el nombre y guarda las frases del cliente de la prueba abierta."""

    _name = "pegote.escenario.save"
    _description = "Guardar escenario"

    conversation_id = fields.Many2one("pegote.conversacion", required=True)
    name = fields.Char(string="Nombre", required=True)

    def action_save(self):
        self.ensure_one()
        if not self.conversation_id:
            raise UserError(self.env._("No hay una prueba abierta para guardar."))
        self.conversation_id.save_as_scenario(self.name)
        return self.conversation_id._action_open()
