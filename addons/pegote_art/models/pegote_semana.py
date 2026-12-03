from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.misc import format_date

from ..services import capacity
from .res_company import DEFAULT_WEEK_CAPACITY

WEEK_AVAILABILITY = [
    ("free", "Libre"),
    ("full", "Completa"),
    ("blocked", "Bloqueada"),
]


class PegoteSemana(models.Model):
    """Semana de producción y entrega (de lunes a domingo) con su capacidad en cuadros.

    La ocupan los pedidos confirmados y las reservas sin pagar vigentes (services/capacity.py).
    Los cambios de capacidad y de bloqueo quedan en el historial (P1.17).
    """

    _name = "pegote.semana"
    _description = "Semana de entrega"
    _inherit = ["mail.thread"]
    _order = "date_start"

    date_start = fields.Date(string="Lunes", required=True)
    date_end = fields.Date(string="Domingo", compute="_compute_date_end", store=True)
    name = fields.Char(string="Semana", compute="_compute_name", store=True)
    short_name = fields.Char(string="Semana corta", compute="_compute_short_name")
    capacity = fields.Integer(
        string="Cuadros que puedes pintar",
        default=DEFAULT_WEEK_CAPACITY,
        tracking=True,
    )
    blocked = fields.Boolean(string="Bloqueada", tracking=True, help="No admite reservas ni confirmaciones nuevas.")
    order_ids = fields.One2many("sale.order", "semana_id", string="Pedidos")
    waitlist_ids = fields.One2many("pegote.espera", "semana_id", string="Lista de espera")
    confirmed_count = fields.Integer(string="Confirmados", compute="_compute_load")
    reserved_count = fields.Integer(string="Reservados, sin pagar", compute="_compute_load")
    free_count = fields.Integer(string="Libres", compute="_compute_load")
    load_label = fields.Char(string="Ocupación", compute="_compute_load")
    availability = fields.Selection(WEEK_AVAILABILITY, string="Estado", compute="_compute_load")
    waiting_count = fields.Integer(string="En espera", compute="_compute_waiting_count")

    _date_start_unique = models.Constraint("UNIQUE(date_start)", "Esa semana ya existe.")
    _capacity_positive = models.Constraint("CHECK(capacity >= 0)", "La capacidad no puede ser negativa.")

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

    @api.depends("date_start")
    def _compute_short_name(self):
        """«S52 · 21 – 27 dic», como en la maqueta (3c · Semanas)."""
        for week in self:
            if not week.date_start:
                week.short_name = False
                continue
            start, end = week.date_start, week.date_start + timedelta(days=6)
            first = format_date(self.env, start, date_format="d" if start.month == end.month else "d MMM")
            week.short_name = f"S{start.isocalendar()[1]} · {first} – {format_date(self.env, end, date_format='d MMM')}"

    @api.depends("capacity", "blocked", "order_ids.pegote_stage", "order_ids.pegote_reserved_until")
    def _compute_load(self):
        now = fields.Datetime.now()
        for week in self:
            if not week.id:
                week.update({"confirmed_count": 0, "reserved_count": 0, "free_count": week.capacity, "load_label": ""})
                week.availability = "blocked" if week.blocked else "free"
                continue
            week.confirmed_count = capacity.confirmed_count(week)
            week.reserved_count = capacity.reserved_count(week, now=now)
            week.free_count = capacity.free_count(week, now=now)
            taken = week.confirmed_count + week.reserved_count
            if week.blocked:
                week.availability, week.load_label = "blocked", "—"
            else:
                week.availability = "free" if week.free_count else "full"
                week.load_label = self.env._("%(taken)s de %(capacity)s", taken=taken, capacity=week.capacity)

    @api.depends("waitlist_ids.state")
    def _compute_waiting_count(self):
        for week in self:
            week.waiting_count = len(week.waitlist_ids.filtered(lambda entry: entry.state == "waiting"))

    @api.constrains("date_start")
    def _check_date_start_monday(self):
        for week in self:
            # Sin fecha lo para la restricción de obligatorio, no esta.
            if week.date_start and week.date_start.weekday() != 0:
                raise ValidationError(self.env._("La semana tiene que empezar en lunes."))

    @api.model_create_multi
    def create(self, vals_list):
        # Capacidad de la empresa (Catálogo → Taller) si no se indica otra.
        company_capacity = self.env.company.pegote_week_capacity
        for vals in vals_list:
            vals.setdefault("capacity", company_capacity)
        return super().create(vals_list)

    def write(self, vals):
        result = super().write(vals)
        if "capacity" in vals or "blocked" in vals:
            self._pegote_notify_waitlist()
        return result

    # --- Acciones (vista de carga, P1.17) ----------------------------------------------

    def action_pegote_block(self):
        self.write({"blocked": True})

    def action_pegote_unblock(self):
        self.write({"blocked": False})

    # --- Lista de espera (P1.16) ---------------------------------------------------------

    def _pegote_notify_waitlist(self):
        """Avisa a los primeros de la lista de espera de cada semana, tantos como huecos libres."""
        for week in self.sudo():
            if week.blocked:
                continue
            free = capacity.free_count(week)
            if not free:
                continue
            waiting = week.waitlist_ids.filtered(lambda entry: entry.state == "waiting").sorted(
                lambda entry: (entry.create_date, entry.id)
            )
            waiting[:free]._pegote_notify()

    # --- Cron ------------------------------------------------------------------------------

    @api.model
    def _cron_pegote_ensure_weeks(self):
        """Mantiene creado medio año de semanas por delante."""
        capacity.ensure_weeks(self.env)
