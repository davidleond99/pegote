from odoo import fields, models

# Valores provisionales hasta que el cliente los confirme (ROADMAP, Decisiones y bloqueos).
DEFAULT_WEEK_CAPACITY = 8
DEFAULT_RESERVATION_HOURS = 48


class ResCompany(models.Model):
    _inherit = "res.company"

    pegote_week_capacity = fields.Integer(
        string="Cuadros por semana",
        default=DEFAULT_WEEK_CAPACITY,
        help="Capacidad con la que se crean las semanas nuevas. Cada semana se puede ajustar a mano.",
    )
    pegote_reservation_hours = fields.Integer(
        string="Horas de reserva sin pagar",
        default=DEFAULT_RESERVATION_HOURS,
        help="Tiempo que se guarda la semana desde que se envía el enlace de pago.",
    )
    pegote_responsible_id = fields.Many2one(
        "res.users",
        string="Responsable de avisos",
        domain=[("share", "=", False)],
        help="Recibe los avisos que necesitan a una persona (medida especial, semana llena tras "
        "pagar, hueco libre) cuando el pedido no tiene comercial asignado.",
    )
