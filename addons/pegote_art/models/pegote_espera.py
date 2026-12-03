from odoo import api, fields, models

WAITLIST_STATES = [
    ("waiting", "En espera"),
    ("notified", "Avisado"),
    ("cancelled", "Retirado"),
]


class PegoteEspera(models.Model):
    """Pedido apuntado a la lista de espera de una semana completa (P1.16).

    Cuando se libera un hueco, los primeros en apuntarse reciben un aviso (actividad para
    una persona del equipo y nota en el pedido); el asistente lo usará para escribir al
    cliente (H3).
    """

    _name = "pegote.espera"
    _description = "Lista de espera de una semana"
    _order = "semana_id, create_date, id"

    semana_id = fields.Many2one("pegote.semana", required=True, ondelete="cascade", index=True)
    order_id = fields.Many2one("sale.order", string="Pedido", required=True, ondelete="cascade", index=True)
    partner_id = fields.Many2one(related="order_id.partner_id", string="Cliente", store=True)
    state = fields.Selection(WAITLIST_STATES, string="Estado", required=True, default="waiting", index=True)
    notified_date = fields.Datetime(string="Avisado el", readonly=True)
    note = fields.Char(string="Nota")

    _order_week_unique = models.Constraint(
        "UNIQUE(semana_id, order_id)", "Ese pedido ya está en la lista de espera de esa semana."
    )

    @api.depends("semana_id", "order_id")
    def _compute_display_name(self):
        for entry in self:
            entry.display_name = f"{entry.order_id.display_name} · {entry.semana_id.short_name or ''}"

    def _pegote_notify(self):
        """Marca como avisados y deja el aviso a una persona en cada pedido."""
        now = fields.Datetime.now()
        for entry in self:
            entry.write({"state": "notified", "notified_date": now})
            order = entry.order_id
            order.activity_schedule(
                "pegote_art.mail_activity_type_waitlist_slot",
                user_id=order._pegote_responsible_user().id,
                note=self.env._(
                    "Se ha liberado un hueco en %(week)s: ofrécelo al cliente.", week=entry.semana_id.short_name
                ),
            )
            order._message_log(body=self.env._("Hueco libre en %(week)s (lista de espera).", week=entry.semana_id.name))

    def action_pegote_cancel(self):
        self.write({"state": "cancelled"})
