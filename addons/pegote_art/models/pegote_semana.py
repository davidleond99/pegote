from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class PegoteSemana(models.Model):
    """Semana de producción y entrega (de lunes a domingo).

    Mínimo para enlazarla desde el pedido (P1.1). Capacidad, reservas, ocupación
    y bloqueo llegan con la gestión de capacidad (P1.13).
    """

    _name = "pegote.semana"
    _description = "Semana de entrega"
    _order = "date_start"

    date_start = fields.Date(string="Lunes", required=True)
    date_end = fields.Date(string="Domingo", compute="_compute_date_end", store=True)
    name = fields.Char(string="Semana", compute="_compute_name", store=True)

    _date_start_unique = models.Constraint("UNIQUE(date_start)", "Esa semana ya existe.")

    @api.depends("date_start")
    def _compute_date_end(self):
        for week in self:
            week.date_end = week.date_start and week.date_start + timedelta(days=6)

    @api.depends("date_start")
    def _compute_name(self):
        for week in self:
            if not week.date_start:
                week.name = False
                continue
            iso_year, iso_week, _weekday = week.date_start.isocalendar()
            end = week.date_start + timedelta(days=6)
            week.name = f"Semana {iso_week} · {iso_year} ({week.date_start:%d/%m}–{end:%d/%m})"

    @api.constrains("date_start")
    def _check_date_start_monday(self):
        for week in self:
            # Sin fecha lo para la restricción de obligatorio, no esta.
            if week.date_start and week.date_start.weekday() != 0:
                raise ValidationError(self.env._("La semana tiene que empezar en lunes."))
