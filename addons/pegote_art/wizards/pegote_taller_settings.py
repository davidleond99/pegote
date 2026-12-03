from odoo import api, fields, models
from odoo.exceptions import ValidationError

TALLER_FIELDS = ("pegote_week_capacity", "pegote_reservation_hours", "pegote_responsible_id")


class PegoteTallerSettings(models.TransientModel):
    """Ajustes del taller (Catálogo → Taller), solo para el Administrador de Pegote.

    Se guardan en la empresa; Ajustes de Odoo queda para el usuario técnico.
    """

    _name = "pegote.taller.settings"
    _description = "Ajustes del taller"

    pegote_week_capacity = fields.Integer(string="Cuadros por semana", required=True)
    pegote_reservation_hours = fields.Integer(string="Horas de reserva sin pagar", required=True)
    pegote_responsible_id = fields.Many2one("res.users", string="Responsable de avisos", domain=[("share", "=", False)])

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        company = self.env.company.sudo()
        for fname in TALLER_FIELDS:
            if fname in fields_list:
                values[fname] = company[fname].id if fname == "pegote_responsible_id" else company[fname]
        return values

    @api.constrains("pegote_week_capacity", "pegote_reservation_hours")
    def _check_positive(self):
        for settings in self:
            if settings.pegote_week_capacity < 0 or settings.pegote_reservation_hours < 1:
                raise ValidationError(
                    self.env._("La capacidad no puede ser negativa y la reserva dura al menos una hora.")
                )

    def action_save(self):
        self.ensure_one()
        # La empresa solo la modifica el usuario técnico: aquí se guardan únicamente estos campos.
        self.env.company.sudo().write(
            {
                "pegote_week_capacity": self.pegote_week_capacity,
                "pegote_reservation_hours": self.pegote_reservation_hours,
                "pegote_responsible_id": self.pegote_responsible_id.id,
            }
        )
        return {"type": "ir.actions.client", "tag": "soft_reload"}
