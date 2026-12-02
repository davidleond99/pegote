from odoo import api, fields, models
from odoo.exceptions import UserError

PEGOTE_SIZES = [
    ("small", "Pequeño (27×19 cm)"),
    ("medium", "Mediano (33×24 cm)"),
    ("large", "Grande (41×33 cm)"),
    ("large_plus", "Grande Plus (38×55 cm)"),
    ("custom", "Personalizado"),
]

# Fases de la conversación con el cliente (embudo de venta, H3 y H5).
# No confundir con las etapas del pedido (P1.4).
CONVERSATION_PHASES = [
    ("information", "Información"),
    ("availability", "Disponibilidad"),
    ("customization", "Personalización"),
    ("quote", "Presupuesto"),
    ("payment", "Pago"),
    ("confirmation", "Confirmación"),
]

# Etapas del pedido (P1.4): ciclo de vida del encargo, de la consulta al cierre.
PEGOTE_STAGES = [
    ("inquiry", "Consulta"),
    ("quote", "Presupuesto"),
    ("pending_payment", "Pendiente de pago"),
    ("confirmed", "Confirmado"),
    ("production", "Producción"),
    ("shipped", "Enviado"),
    ("done", "Cerrado"),
    ("cancelled", "Cancelado"),
]

# Transiciones manuales permitidas: etapa actual → etapas a las que se puede pasar.
# La confirmación por pago (action_confirm) y la cancelación estándar sincronizan
# la etapa por su cuenta (ver `_sync_pegote_stage`).
PEGOTE_STAGE_TRANSITIONS = {
    "inquiry": {"quote", "cancelled"},
    "quote": {"inquiry", "pending_payment", "cancelled"},
    "pending_payment": {"quote", "confirmed", "cancelled"},
    "confirmed": {"production", "cancelled"},
    "production": {"shipped", "cancelled"},
    "shipped": {"done"},
    "done": set(),
    "cancelled": {"inquiry"},
}

# Etapas anteriores a la confirmación (pedido en presupuesto, estado draft/sent).
PEGOTE_PRE_CONFIRM_STAGES = {"inquiry", "quote", "pending_payment"}
# Etapas en las que el encargo ya ha salido del taller: no se cancela.
PEGOTE_NON_CANCELLABLE_STAGES = {"shipped", "done"}

ORDER_CHANNELS = [
    ("manual", "Manual"),
    ("instagram", "Instagram"),
]


class SaleOrder(models.Model):
    _inherit = "sale.order"

    pegote_size = fields.Selection(PEGOTE_SIZES, string="Tamaño", tracking=True)
    tematica_id = fields.Many2one(
        "pegote.tematica", string="Temática", ondelete="restrict", tracking=True, index="btree_not_null"
    )
    pegote_frame = fields.Boolean(string="Con marco", default=False, tracking=True)
    semana_id = fields.Many2one(
        "pegote.semana", string="Semana de entrega", ondelete="restrict", tracking=True, index="btree_not_null"
    )
    conversation_phase = fields.Selection(
        CONVERSATION_PHASES, string="Fase de la conversación", required=True, default="information", tracking=True
    )
    pegote_channel = fields.Selection(
        ORDER_CHANNELS, string="Origen", required=True, default="manual", tracking=True, index=True
    )
    pegote_stage = fields.Selection(
        PEGOTE_STAGES,
        string="Etapa",
        required=True,
        default="inquiry",
        copy=False,
        tracking=True,
        index=True,
        group_expand="_group_expand_pegote_stage",
    )
    monigote_ids = fields.One2many("pegote.monigote", "order_id", string="Monigotes", copy=True)
    monigote_count = fields.Integer(string="Nº de monigotes", compute="_compute_monigote_count")

    @api.depends("monigote_ids")
    def _compute_monigote_count(self):
        for order in self:
            order.monigote_count = len(order.monigote_ids)

    # --- Etapas ----------------------------------------------------------------------

    @api.model
    def _group_expand_pegote_stage(self, stages, domain):
        """Columnas del tablero: todas las etapas del flujo; «Cancelado» solo si hay alguno."""
        return [stage for stage, _label in PEGOTE_STAGES if stage != "cancelled" or stage in stages]

    def write(self, vals):
        stage = vals.get("pegote_stage")
        sync = self.env.context.get("pegote_stage_sync")
        if stage and not sync:
            self._check_pegote_stage_transition(stage)
        result = super().write(vals)
        if stage and not sync:
            self._apply_pegote_stage(stage)
        return result

    def _check_pegote_stage_transition(self, new_stage):
        """Bloquea los cambios de etapa que no están en PEGOTE_STAGE_TRANSITIONS."""
        labels = dict(self._fields["pegote_stage"]._description_selection(self.env))
        for order in self:
            if order.pegote_stage == new_stage or new_stage in PEGOTE_STAGE_TRANSITIONS[order.pegote_stage]:
                continue
            raise UserError(
                self.env._(
                    "El pedido %(order)s no puede pasar de «%(current)s» a «%(target)s».",
                    order=order.display_name,
                    current=labels[order.pegote_stage],
                    target=labels[new_stage],
                )
            )

    def _apply_pegote_stage(self, stage):
        """Lleva el estado estándar del pedido al de la etapa elegida a mano."""
        if stage == "confirmed":
            self.filtered(lambda order: order.state in ("draft", "sent")).action_confirm()
        elif stage == "cancelled":
            self.filtered(lambda order: order.state != "cancel").action_cancel()
        elif stage == "inquiry":
            self.filtered(lambda order: order.state == "cancel").action_draft()

    def _sync_pegote_stage(self, stage):
        """Fija la etapa sin validar la transición (la marca el flujo estándar)."""
        self.filtered(lambda order: order.pegote_stage != stage).with_context(pegote_stage_sync=True).write(
            {"pegote_stage": stage}
        )

    def action_confirm(self):
        result = super().action_confirm()
        # Confirmar (a mano o por el pago) desde cualquier etapa previa → «Confirmado».
        self.filtered(lambda order: order.pegote_stage in PEGOTE_PRE_CONFIRM_STAGES)._sync_pegote_stage("confirmed")
        return result

    def _action_cancel(self):
        shipped = self.filtered(lambda order: order.pegote_stage in PEGOTE_NON_CANCELLABLE_STAGES)
        if shipped:
            raise UserError(
                self.env._(
                    "No se pueden cancelar pedidos ya enviados o cerrados: %(orders)s.",
                    orders=", ".join(shipped.mapped("display_name")),
                )
            )
        result = super()._action_cancel()
        self._sync_pegote_stage("cancelled")
        return result

    def action_draft(self):
        cancelled = self.filtered(lambda order: order.state == "cancel")
        result = super().action_draft()
        cancelled._sync_pegote_stage("inquiry")
        return result

    def unlink(self):
        # Los monigotes se borran por cascada SQL, que no pasa por el ORM: sus fotos
        # (adjuntos del monigote) se borran aquí, después de las comprobaciones estándar.
        monigote_ids = self.monigote_ids.ids
        result = super().unlink()
        if monigote_ids:
            self.env["ir.attachment"].sudo().search(
                [("res_model", "=", "pegote.monigote"), ("res_id", "in", monigote_ids)]
            ).unlink()
        return result
