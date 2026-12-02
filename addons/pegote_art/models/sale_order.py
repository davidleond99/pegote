from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_date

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

# Portal del cliente (maquetas 1b y 1c): cómo se le llama a cada etapa y qué se le dice.
# La etapa la calcula el pedido; aquí solo se traduce a lenguaje de cliente.
PEGOTE_PORTAL_STAGE_LABELS = {
    "inquiry": "Consulta",
    "quote": "Presupuesto",
    "pending_payment": "Pendiente de pago",
    "confirmed": "Confirmado",
    "production": "En el taller",
    "shipped": "Enviado",
    "done": "Entregado",
    "cancelled": "Cancelado",
}
# Tono de la etiqueta de etapa (chips del sistema Taller: pg-chip-ok/-pay/-neutral).
PEGOTE_PORTAL_STAGE_TONES = {
    "pending_payment": "pay",
    "confirmed": "ok",
    "production": "ok",
    "shipped": "ok",
}
PEGOTE_PORTAL_HEADLINES = {
    "inquiry": "Estamos preparando tu presupuesto",
    "quote": "Tu presupuesto está listo",
    "pending_payment": "Falta el pago para reservar tu semana",
    "confirmed": "Tu cuadro está confirmado",
    "production": "Estamos pintando tu cuadro",
    "shipped": "Tu cuadro va de camino",
    "done": "Tu cuadro ya está en casa",
    "cancelled": "Este pedido está cancelado",
}
# Pasos que ve el cliente en su pedido: (etapa a partir de la que se cumple, texto).
PEGOTE_PORTAL_STEPS = [
    ("confirmed", "Pagado"),
    ("confirmed", "Confirmado"),
    ("production", "En el taller"),
    ("shipped", "Enviado"),
]
PEGOTE_STAGE_ORDER = [stage for stage, _label in PEGOTE_STAGES if stage != "cancelled"]

ORDER_CHANNELS = [
    ("manual", "Manual"),
    ("instagram", "Instagram"),
]


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # Identificador único del encargo (P1.6): la referencia de la secuencia estándar
    # (S00001…) no se puede repetir en la misma empresa.
    _pegote_name_company_uniq = models.Constraint(
        "UNIQUE(company_id, name)",
        "Ya existe un pedido con esa referencia.",
    )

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

    # --- Portal del cliente ------------------------------------------------------------

    def _get_pegote_portal_stage(self):
        """Etapa tal como la ve el cliente: texto y tono de la etiqueta (ok, pay o neutral)."""
        self.ensure_one()
        return {
            "label": self.env._(PEGOTE_PORTAL_STAGE_LABELS[self.pegote_stage]),
            "tone": PEGOTE_PORTAL_STAGE_TONES.get(self.pegote_stage, "neutral"),
        }

    def _get_pegote_portal_headline(self):
        """Frase de cabecera del pedido en el portal (maqueta 1c) y su explicación."""
        self.ensure_one()
        title = self.env._(PEGOTE_PORTAL_HEADLINES[self.pegote_stage])
        week = self._get_pegote_week_range()
        text = ""
        if self.pegote_stage in ("confirmed", "production") and week:
            text = self.env._("Lo pintamos la semana %(week)s.", week=week)
        elif self.pegote_stage == "pending_payment" and week:
            text = self.env._("En cuanto se reciba el pago, lo pintamos la semana %(week)s.", week=week)
        elif self.pegote_stage == "shipped":
            text = self.env._("Te avisaremos por Instagram con el seguimiento del envío.")
        elif self.pegote_stage == "cancelled":
            text = self.env._("Escríbenos si quieres retomarlo.")
        return {"title": title, "text": text}

    def _get_pegote_portal_steps(self):
        """Pasos del encargo para el cliente, cada uno hecho, actual o pendiente."""
        self.ensure_one()
        if self.pegote_stage == "cancelled":
            return []
        reached = PEGOTE_STAGE_ORDER.index(self.pegote_stage)
        done_all = self.pegote_stage == "done"
        thresholds = [PEGOTE_STAGE_ORDER.index(stage) for stage, _label in PEGOTE_PORTAL_STEPS]
        steps = []
        for position, (_stage, label) in enumerate(PEGOTE_PORTAL_STEPS):
            next_reached = position + 1 < len(thresholds) and reached >= thresholds[position + 1]
            if reached < thresholds[position]:
                state = "todo"
            elif next_reached or done_all:
                state = "done"
            else:
                state = "current"  # último paso alcanzado
            steps.append({"label": self.env._(label), "state": state})
        return steps

    def _get_pegote_piece_summary(self):
        """Resumen del cuadro en una línea: «Mediano (33×24 cm) · Fútbol · 2 monigotes · con marco»."""
        self.ensure_one()
        parts = []
        if self.pegote_size:
            parts.append(dict(self._fields["pegote_size"]._description_selection(self.env))[self.pegote_size])
        if self.tematica_id:
            parts.append(self.tematica_id.name)
        if self.monigote_count:
            parts.append(
                self.env._("1 monigote")
                if self.monigote_count == 1
                else self.env._("%(count)s monigotes", count=self.monigote_count)
            )
        if self.pegote_size or self.tematica_id or self.monigote_count:
            parts.append(self.env._("con marco") if self.pegote_frame else self.env._("sin marco"))
        return " · ".join(parts)

    def _get_pegote_monigote_names(self):
        """Monigotes por su nombre, como los llama el cliente: «Papá, Lucía»."""
        self.ensure_one()
        return ", ".join(monigote.name or monigote.display_name for monigote in self.monigote_ids)

    def _get_pegote_portal_card(self):
        """Textos de la tarjeta del cuadro (maquetas 1b y 1c).

        «Playa · Mediano con marco» de título y «33×24 cm · Papá y Lucía» debajo.
        """
        self.ensure_one()
        size_name, measure = "", ""
        if self.pegote_size:
            label = dict(self._fields["pegote_size"]._description_selection(self.env))[self.pegote_size]
            size_name, _sep, rest = label.partition(" (")
            measure = rest.rstrip(")")
        if size_name and self.pegote_frame:
            size_name = self.env._("%(size)s con marco", size=size_name)
        title = " · ".join(part for part in (self.tematica_id.name, size_name) if part)
        names = [monigote.name or monigote.display_name for monigote in self.monigote_ids]
        people = "".join(names)
        if len(names) > 1:
            people = self.env._("%(first)s y %(last)s", first=", ".join(names[:-1]), last=names[-1])
        details = " · ".join(part for part in (measure, people) if part)
        return {"title": title or self.name, "details": details}

    def _get_pegote_week_range(self, short=False):
        """Semana de entrega en palabras: «del 14 al 20 de diciembre» o, corta, «14 – 20 dic»."""
        self.ensure_one()
        week = self.semana_id
        if not week:
            return ""
        start, end = week.date_start, week.date_end
        if short:
            first = format_date(self.env, start, date_format="d" if start.month == end.month else "d MMM")
            return f"{first} – {format_date(self.env, end, date_format='d MMM')}"
        if start.month == end.month:
            return self.env._(
                "del %(start)s al %(end)s",
                start=start.day,
                end=format_date(self.env, end, date_format="d 'de' MMMM"),
            )
        return self.env._(
            "del %(start)s al %(end)s",
            start=format_date(self.env, start, date_format="d 'de' MMMM"),
            end=format_date(self.env, end, date_format="d 'de' MMMM"),
        )

    def _get_pegote_week_number(self):
        """«Semana 51» (número ISO), como en la maqueta."""
        self.ensure_one()
        if not self.semana_id:
            return ""
        return self.env._("Semana %(number)s", number=self.semana_id.date_start.isocalendar()[1])

    @api.model
    def _get_pegote_portal_summary(self, orders):
        """Resumen del inicio del portal (maqueta 1b): pedido en curso, anteriores, entrega y pago."""
        open_orders = orders.filtered(lambda order: order.pegote_stage not in ("done", "cancelled"))
        # El pedido en curso es el más avanzado de los abiertos; a igualdad, el más reciente.
        current = open_orders.sorted(
            lambda order: (PEGOTE_STAGE_ORDER.index(order.pegote_stage), order.date_order), reverse=True
        )[:1]
        unpaid = orders.filtered(lambda order: order.pegote_stage in ("quote", "pending_payment"))
        currency = orders[:1].currency_id or self.env.company.currency_id
        summary = {
            "current": current,
            "previous": orders - current,
            "current_note": "",
            "delivery": "",
            "delivery_note": "",
            "pending_amount": sum(unpaid.mapped("amount_total")),
            "pending_note": (
                self.env._("Todo al día") if not unpaid else self.env._("%(count)s por pagar", count=len(unpaid))
            ),
            "currency": currency,
        }
        if current:
            stage = current._get_pegote_portal_stage()["label"]
            week = current._get_pegote_week_number()
            summary["current_note"] = (
                self.env._("%(stage)s · entrega %(week)s", stage=stage, week=week.lower()) if week else stage
            )
            summary["delivery"] = current._get_pegote_week_range(short=True)
            summary["delivery_note"] = self.env._("Te avisaremos por Instagram") if summary["delivery"] else ""
        return summary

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

    @api.model_create_multi
    def create(self, vals_list):
        # Los monigotes que llegan con el pedido son parte de su creación: no van al historial.
        orders = super(SaleOrder, self.with_context(pegote_monigote_nolog=True)).create(vals_list)
        return orders.with_env(self.env)

    def _log_monigote_lines(self, lines_by_order, title):
        """Nota en el historial de cada pedido: un título y una línea por monigote."""
        for order in self:
            lines = lines_by_order.get(order)
            if not lines:
                continue
            items = Markup().join(Markup("<li>%s</li>") % line for line in lines)
            order._message_log(body=Markup("<p>%s</p><ul>%s</ul>") % (title, items))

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
