from datetime import timedelta

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import format_amount, format_date, format_datetime

from ..services import capacity, conversation, escalation, instagram, payment, pricing

PEGOTE_SIZES = [
    ("small", "Pequeño (27×19 cm)"),
    ("medium", "Mediano (33×24 cm)"),
    ("large", "Grande (41×33 cm)"),
    ("large_plus", "Grande Plus (38×55 cm)"),
    ("custom", "Personalizado"),
]

# Fases de la conversación con el cliente (embudo de venta, H3 y H5).
# No confundir con las etapas del pedido (P1.4). El orden y las transiciones
# los decide services/conversation.py.
_CONVERSATION_PHASE_LABELS = {
    "information": "Información",
    "availability": "Disponibilidad",
    "customization": "Personalización",
    "quote": "Presupuesto",
    "payment": "Pago",
    "confirmation": "Confirmación",
}
CONVERSATION_PHASES = [(phase, _CONVERSATION_PHASE_LABELS[phase]) for phase in conversation.PHASES]

# Lo que falta para avanzar, en el orden en que se le dice al equipo.
CONVERSATION_GAP_LABELS = {
    "size": "el tamaño",
    "theme": "una temática del catálogo (si es nueva, la revisa una persona)",
    "week": "la semana de entrega",
    "blocked": "una semana que no esté bloqueada",
    "room": "un hueco libre en esa semana",
    "monigotes": "la ficha de cada monigote",
    "monigote_detail": "el pelo, la ropa y una foto de cada monigote",
    "monigote_summary": "que el cliente confirme el resumen de los monigotes",
    "canvas_price": "el precio del lienzo a medida",
    "frame_price": "el precio del marco a medida",
    "price": "un precio calculado",
    "customer": "el nombre, la dirección de envío, el teléfono y el DNI",
    "confirmed": "el pedido confirmado",
}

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

# Medida especial: presupuesto manual (P1.10).
CUSTOM_SIZE = pricing.CUSTOM_SIZE
# Campos del pedido que cambian el presupuesto: al tocarlos se regeneran sus líneas (P1.11).
QUOTE_FIELDS = {
    "pegote_size",
    "pegote_frame",
    "pegote_monigote_qty",
    "pegote_custom_price",
    "pegote_custom_frame_price",
    "tematica_id",
    "pricelist_id",
}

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
    pegote_details = fields.Text(
        string="Detalles del cuadro",
        tracking=True,
        help="Lo que pide el cliente para el cuadro: colores del fondo, un objeto, cómo es "
        "(«la bici con tres ruedas»). Lo apunta el asistente o el equipo.",
    )
    semana_id = fields.Many2one(
        "pegote.semana", string="Semana de entrega", ondelete="restrict", tracking=True, index="btree_not_null"
    )
    conversation_phase = fields.Selection(
        CONVERSATION_PHASES,
        string="Fase de la conversación",
        required=True,
        default="information",
        copy=False,
        tracking=True,
        help="Recorrido con el cliente. Avanza un paso cada vez, cuando ya están los datos de esa fase. "
        "Al confirmar el pedido, la conversación se queda en Confirmación.",
    )
    pegote_channel = fields.Selection(
        ORDER_CHANNELS,
        string="Origen",
        required=True,
        default="manual",
        tracking=True,
        index=True,
        help="Por dónde llegó el pedido: por Instagram o creado a mano por el equipo.",
    )
    pegote_instagram_user_id = fields.Char(related="partner_id.pegote_instagram_user_id", string="ID de Instagram")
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
    pegote_monigotes_confirmed = fields.Boolean(
        string="Resumen de monigotes confirmado",
        default=False,
        copy=False,
        tracking=True,
        help="El cliente ha confirmado el resumen de cada monigote. Si cambia un dato, hay que confirmarlo otra vez.",
    )
    monigote_count = fields.Integer(string="Nº de monigotes", compute="_compute_monigote_count")

    # Cotizador (P1.9–P1.11)
    pegote_monigote_qty = fields.Integer(
        string="Monigotes del cuadro",
        compute="_compute_pegote_monigote_qty",
        store=True,
        readonly=False,
        precompute=True,
        tracking=True,
        help="Monigotes del cuadro, incluido el del precio base. Nunca menos que las fichas de monigote.",
    )
    pegote_manual_quote = fields.Boolean(
        string="Presupuesto manual", compute="_compute_pegote_manual_quote", store=True, index=True
    )
    pegote_custom_price = fields.Monetary(
        string="Precio del lienzo a medida", tracking=True, help="Medida especial: precio con IVA, a mano."
    )
    pegote_custom_frame_price = fields.Monetary(
        string="Precio del marco a medida", tracking=True, help="Medida especial con marco: precio con IVA, a mano."
    )

    # Capacidad (P1.13–P1.16)
    pegote_reserved_until = fields.Datetime(
        string="Semana reservada hasta", copy=False, readonly=True, tracking=True, index="btree_not_null"
    )
    pegote_has_reservation = fields.Boolean(string="Reserva vigente", compute="_compute_pegote_has_reservation")
    pegote_week_conflict = fields.Boolean(
        string="Revisar la semana",
        copy=False,
        readonly=True,
        tracking=True,
        help="Se pagó cuando la semana ya estaba llena: hay que buscarle otra.",
    )
    pegote_week_availability = fields.Selection(related="semana_id.availability", string="Estado de la semana")
    waitlist_ids = fields.One2many("pegote.espera", "order_id", string="Listas de espera")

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
        if self.pegote_stage == "quote" and self.pegote_link_expired:
            return {
                "title": self.env._("Tu enlace de pago ha caducado"),
                "text": self.env._(
                    "La semana ya no está reservada. Escríbenos por Instagram y te mandamos un enlace nuevo."
                ),
            }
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
        previous = {order: order.pegote_stage for order in self}
        phase = vals.get("conversation_phase")
        previous_phases = {order: order.conversation_phase for order in self} if phase else {}
        previous_qty = {order.id: order.pegote_monigote_qty for order in self} if "pegote_monigote_qty" in vals else {}
        old_weeks = self.semana_id
        was_custom = self.filtered(lambda order: order.pegote_size == CUSTOM_SIZE)
        to_reserve = self.browse()
        if stage and not sync:
            self._check_pegote_stage_transition(stage)
            if stage == "pending_payment":
                to_reserve = self.filtered(lambda order: order.pegote_stage != "pending_payment")
                to_reserve._pegote_check_room("reserve")
            elif stage == "confirmed":
                self.filtered(lambda order: order.pegote_stage in PEGOTE_PRE_CONFIRM_STAGES)._pegote_check_room(
                    "confirm"
                )
        if "semana_id" in vals and not sync:
            self._pegote_check_week_change(vals["semana_id"])
        if phase:
            # El mismo guardado puede traer el tamaño, la semana o la ficha: se comprueba
            # con los datos ya escritos y, si no toca, se deshace solo ese guardado.
            with self.env.cr.savepoint():
                result = super().write(vals)
                self._pegote_check_conversation_move(previous_phases)
        else:
            result = super().write(vals)
        if previous_qty and not self.env.context.get("pegote_keep_monigote_confirmation"):
            changed = self.filtered(lambda order: order.pegote_monigote_qty != previous_qty.get(order.id))
            changed._pegote_forget_monigote_confirmation()
        if stage and not sync:
            to_reserve._pegote_set_reservation()
            # Con la semana reservada, el pedido queda listo para cobrarse con su enlace (P2.2).
            to_reserve._pegote_prepare_payment()
            self._apply_pegote_stage(stage, previous)
        if "semana_id" in vals and not sync:
            self.filtered("pegote_week_conflict").with_context(pegote_stage_sync=True).write(
                {"pegote_week_conflict": False}
            )
            (old_weeks - self.semana_id)._pegote_notify_waitlist()
        if "pegote_size" in vals:
            (self - was_custom)._pegote_notify_manual_quote()
        if QUOTE_FIELDS.intersection(vals) and not self.env.context.get("pegote_quote_sync"):
            self._pegote_update_quote_lines()
        if "name" in vals:
            self.monigote_ids._name_photos()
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

    def _pegote_check_conversation_move(self, previous_phases):
        """Bloquea un cambio de fase que se salta el recorrido o al que le faltan datos."""
        labels = dict(self._fields["conversation_phase"]._description_selection(self.env))
        for order in self:
            current = previous_phases[order]
            target = order.conversation_phase
            if current == target:
                continue
            if not conversation.can_move(current, target):
                if current == "confirmation":
                    raise UserError(
                        self.env._(
                            "La conversación de %(order)s ya está confirmada y no vuelve atrás.",
                            order=order.display_name,
                        )
                    )
                following = conversation.next_phase(current)
                raise UserError(
                    self.env._(
                        "La conversación de %(order)s no puede saltar de «%(current)s» a «%(target)s». "
                        "El paso siguiente es «%(following)s».",
                        order=order.display_name,
                        current=labels[current],
                        target=labels[target],
                        following=labels[following],
                    )
                )
            if conversation.phase_index(target) < conversation.phase_index(current):
                continue
            missing = conversation.gaps(order, target)
            if missing:
                raise UserError(
                    self.env._(
                        "Para pasar la conversación de %(order)s a «%(target)s» falta: %(missing)s.",
                        order=order.display_name,
                        target=labels[target],
                        missing=", ".join(self.env._(CONVERSATION_GAP_LABELS[code]) for code in missing),
                    )
                )

    def _apply_pegote_stage(self, stage, previous=None):
        """Lleva el estado estándar del pedido (y su reserva) al de la etapa elegida a mano."""
        previous = previous or {}
        if stage == "confirmed":
            self.filtered(lambda order: order.state in ("draft", "sent")).action_confirm()
        elif stage == "cancelled":
            self.filtered(lambda order: order.state != "cancel").action_cancel()
        elif stage == "inquiry":
            self.filtered(lambda order: order.state == "cancel").action_draft()
        if stage in ("inquiry", "quote"):
            # Vuelve atrás desde «Pendiente de pago»: la semana deja de estar reservada.
            self.filtered(lambda order: previous.get(order) == "pending_payment")._pegote_release_reservation()

    def _sync_pegote_stage(self, stage):
        """Fija la etapa sin validar la transición (la marca el flujo estándar)."""
        self.filtered(lambda order: order.pegote_stage != stage).with_context(pegote_stage_sync=True).write(
            {"pegote_stage": stage}
        )

    def action_confirm(self):
        # Confirmación segura (P1.15): con la semana bloqueada se vuelve a contar. Si ya no
        # cabe (p. ej. la reserva caducó y otro ocupó el hueco), el pedido se confirma igual
        # —el cliente ya ha pagado— y queda marcado para que una persona le busque semana.
        to_place = self.filtered(lambda order: order.pegote_stage in PEGOTE_PRE_CONFIRM_STAGES and order.semana_id)
        capacity.lock_weeks(to_place.semana_id)
        conflicts = self.browse()
        for week in to_place.semana_id:
            batch = to_place.filtered(lambda order, week=week: order.semana_id == week)
            free = capacity.free_count(week, exclude_orders=batch)
            # Primero los que tienen su reserva vigente: ese hueco ya era suyo.
            batch = batch.sorted(lambda order: (not order.pegote_has_reservation, order.id))
            conflicts |= batch[free:]
        result = super().action_confirm()
        self.filtered(lambda order: order.pegote_stage in PEGOTE_PRE_CONFIRM_STAGES)._sync_pegote_stage("confirmed")
        to_place.filtered("pegote_reserved_until").with_context(pegote_stage_sync=True).write(
            {"pegote_reserved_until": False}
        )
        conflicts._pegote_flag_week_conflict()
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
        weeks = self.semana_id
        result = super()._action_cancel()
        self._sync_pegote_stage("cancelled")
        self.filtered("pegote_reserved_until").with_context(pegote_stage_sync=True).write(
            {"pegote_reserved_until": False}
        )
        weeks._pegote_notify_waitlist()
        return result

    def action_draft(self):
        cancelled = self.filtered(lambda order: order.state == "cancel")
        result = super().action_draft()
        cancelled._sync_pegote_stage("inquiry")
        return result

    @api.model_create_multi
    def create(self, vals_list):
        # Los monigotes que llegan con el pedido son parte de su creación: no van al historial.
        # Si la fase del alta no toca, el savepoint deshace el pedido entero.
        with self.env.cr.savepoint():
            orders = super(SaleOrder, self.with_context(pegote_monigote_nolog=True)).create(vals_list)
            orders = orders.with_env(self.env)
            orders.filtered("pegote_size")._pegote_update_quote_lines()
            orders._pegote_notify_manual_quote()
            orders._pegote_check_conversation_move(dict.fromkeys(orders, "information"))
            return orders

    # --- Cotizador (P1.9–P1.11) ----------------------------------------------------------

    @api.depends("monigote_ids")
    def _compute_pegote_monigote_qty(self):
        # Nunca menos que las fichas de monigote; se puede subir a mano antes de tener sus datos.
        for order in self:
            order.pegote_monigote_qty = max(order.pegote_monigote_qty or 1, len(order.monigote_ids))

    @api.depends("pegote_size")
    def _compute_pegote_manual_quote(self):
        for order in self:
            order.pegote_manual_quote = order.pegote_size == CUSTOM_SIZE

    @api.constrains("pegote_monigote_qty")
    def _check_pegote_monigote_qty(self):
        if any(order.pegote_monigote_qty < 1 for order in self):
            raise ValidationError(self.env._("Un Pegote lleva al menos un monigote."))

    def _pegote_monigotes_for_quote(self):
        self.ensure_one()
        return max(self.pegote_monigote_qty or 1, len(self.monigote_ids))

    def _pegote_get_quote(self):
        """Presupuesto del pedido según el cotizador (services/pricing.py)."""
        self.ensure_one()
        custom = self.pegote_size == CUSTOM_SIZE
        return pricing.compute_quote(
            self.env,
            self.pegote_size,
            self._pegote_monigotes_for_quote(),
            bool(self.pegote_frame),
            custom_price=(self.pegote_custom_price or None) if custom else None,
            custom_frame_price=(self.pegote_custom_frame_price or None) if custom and self.pegote_frame else None,
            pricelist=self.pricelist_id or None,
        )

    def _pegote_line_name(self, line):
        if line.kind == "canvas":
            parts = [line.product.name, self.tematica_id.name, self.env._("1 monigote")]
            return " · ".join(part for part in parts if part)
        return line.product.name

    def _pegote_update_quote_lines(self):
        """Sustituye las líneas generadas por el cotizador; las añadidas a mano se quedan."""
        for order in self:
            if order.state not in ("draft", "sent") or order.locked:
                continue
            generated = order.order_line.filtered("pegote_generated")
            commands = [Command.unlink(line.id) for line in generated]
            if order.pegote_size:
                quote = order._pegote_get_quote()
                commands += [
                    Command.create(
                        {
                            "product_id": line.product.id,
                            "name": order._pegote_line_name(line),
                            "product_uom_qty": line.quantity,
                            "price_unit": line.price_unit or 0.0,
                            "pegote_generated": True,
                            "sequence": position,
                        }
                    )
                    for position, line in enumerate(quote.lines, start=1)
                ]
            if commands:
                order.with_context(pegote_quote_sync=True).write({"order_line": commands})

    def action_pegote_update_quote(self):
        self._pegote_update_quote_lines()
        return True

    # --- Factura (P2.5) -------------------------------------------------------------------

    def _pegote_missing_invoice_data(self):
        """Datos del cliente que faltan para facturar: nombre, dirección completa y DNI."""
        self.ensure_one()
        partner = self.partner_invoice_id
        checks = [
            (partner.name, self.env._("nombre")),
            (partner.street, self.env._("dirección")),
            (partner.zip, self.env._("código postal")),
            (partner.city, self.env._("ciudad")),
            (partner.country_id, self.env._("país")),
            (partner.commercial_partner_id.vat, self.env._("DNI")),
        ]
        return [label for value, label in checks if not value]

    def _pegote_check_invoice_data(self):
        problems = [
            self.env._(
                "%(order)s (%(customer)s): falta %(missing)s",
                order=order.name,
                customer=order.partner_invoice_id.display_name,
                missing=", ".join(missing),
            )
            for order in self
            if (missing := order._pegote_missing_invoice_data())
        ]
        if problems:
            raise UserError(
                self.env._(
                    "Completa los datos del cliente antes de facturar:\n%(problems)s", problems="\n".join(problems)
                )
            )

    def _pegote_filter_invoiceable(self):
        """Pedidos que se pueden facturar: con nombre, dirección y DNI del cliente.

        Al facturar a mano, si falta algo se dice qué. En la factura automática al pagar
        (contexto ``pegote_invoice_skip_incomplete``) un pago ya hecho nunca se rechaza por
        esto: esos pedidos se quedan sin factura y una persona los completa.
        """
        if not self.env.context.get("pegote_invoice_skip_incomplete"):
            self._pegote_check_invoice_data()
            return self
        incomplete = self.filtered(lambda order: order._pegote_missing_invoice_data())
        incomplete._pegote_notify_missing_invoice_data()
        return self - incomplete

    def _create_invoices(self, grouped=False, final=False, date=None):
        # La factura lleva nombre, dirección y DNI del cliente (docs/requisitos.md · Facturación).
        orders = self._pegote_filter_invoiceable()
        if not orders:
            return self.env["account.move"]
        return super(SaleOrder, orders)._create_invoices(grouped=grouped, final=final, date=date)

    def _pegote_notify_missing_invoice_data(self):
        for order in self:
            order._pegote_schedule_once(
                "pegote_art.mail_activity_type_invoice_data",
                self.env._(
                    "Pagado, pero falta %(missing)s del cliente para la factura. Complétalo y pulsa «Crear factura».",
                    missing=", ".join(order._pegote_missing_invoice_data()),
                ),
            )

    # --- Avisos a una persona (P1.10, P1.15, P1.16) ---------------------------------------

    def _pegote_responsible_user(self):
        """Quién recibe los avisos del pedido: su comercial, el responsable de la empresa o el administrador."""
        self.ensure_one()
        for user in (self.user_id, self.company_id.pegote_responsible_id):
            if user and user.active and not user.share:
                return user
        return self.env.ref("base.user_admin")

    def _pegote_schedule_once(self, xmlid, note):
        activity_type = self.env.ref(xmlid)
        for order in self:
            if order.activity_ids.filtered(lambda activity: activity.activity_type_id == activity_type):
                continue
            order.activity_schedule(xmlid, user_id=order._pegote_responsible_user().id, note=note)

    def _pegote_forget_monigote_confirmation(self):
        """Un dato del monigote ha cambiado: el resumen confirmado ya no vale."""
        confirmed = self.filtered("pegote_monigotes_confirmed")
        if not confirmed or self.env.context.get("pegote_keep_monigote_confirmation"):
            return
        confirmed.with_context(pegote_keep_monigote_confirmation=True).write({"pegote_monigotes_confirmed": False})

    def _pegote_add_detail(self, detail):
        """Apunta un detalle del cuadro en su línea, sin repetir uno que ya está."""
        detail = (detail or "").strip()
        for order in self:
            lines = (order.pegote_details or "").splitlines()
            if detail and detail.casefold() not in (line.strip().casefold() for line in lines):
                order.pegote_details = "\n".join([*lines, detail])

    def pegote_hand_off(self, note):
        """Avisa a una persona para que tome la conversación. No duplica el aviso."""
        self._pegote_schedule_once(
            "pegote_art.mail_activity_type_handoff",
            note,
        )

    def _pegote_notify_manual_quote(self):
        """Medida especial: presupuesto manual, lo prepara una persona (P1.10)."""
        self.filtered(lambda order: order.pegote_size == CUSTOM_SIZE)._pegote_schedule_once(
            "pegote_art.mail_activity_type_manual_quote",
            self.env._("Medida especial: pon el precio del lienzo (y del marco, si lo lleva) en el pedido."),
        )

    def _pegote_flag_week_conflict(self):
        """Semana llena tras pagar (P1.15): revisión humana."""
        if not self:
            return
        self.with_context(pegote_stage_sync=True).write({"pegote_week_conflict": True})
        for order in self:
            order._message_log(
                body=self.env._(
                    "Pagado, pero %(week)s ya no tenía hueco: hay que buscarle otra semana.",
                    week=order.semana_id.name,
                )
            )
        self._pegote_schedule_once(
            "pegote_art.mail_activity_type_week_conflict",
            self.env._("La semana se llenó antes del pago. Elige otra semana y avisa al cliente."),
        )

    def action_pegote_join_waitlist(self):
        for order in self:
            if not order.semana_id:
                raise UserError(self.env._("Elige primero la semana que quiere el cliente."))
            if not order.waitlist_ids.filtered(lambda entry, order=order: entry.semana_id == order.semana_id):
                self.env["pegote.espera"].create({"semana_id": order.semana_id.id, "order_id": order.id})
        return True

    # --- Capacidad (P1.13–P1.15) -----------------------------------------------------------

    @api.depends("pegote_reserved_until")
    def _compute_pegote_has_reservation(self):
        now = fields.Datetime.now()
        for order in self:
            order.pegote_has_reservation = bool(order.pegote_reserved_until and order.pegote_reserved_until > now)

    def _pegote_check_ready_for_payment(self):
        for order in self:
            if not order.semana_id:
                raise UserError(
                    self.env._(
                        "Elige la semana de entrega de %(order)s antes de enviar el enlace de pago.", order=order.name
                    )
                )
            if order.pegote_size and not order._pegote_get_quote().priced:
                raise UserError(
                    self.env._(
                        "%(order)s es de medida especial: pon su precio antes de enviar el enlace de pago.",
                        order=order.name,
                    )
                )

    def _pegote_check_room(self, purpose):
        """Comprueba, con las semanas bloqueadas, que los pedidos caben en su semana.

        :param purpose: ``reserve`` (enlace de pago) o ``confirm`` (confirmación a mano)
        """
        if purpose == "reserve":
            self._pegote_check_ready_for_payment()
        orders = self.filtered("semana_id")
        capacity.lock_weeks(orders.semana_id)
        for week in orders.semana_id:
            batch = orders.filtered(lambda order, week=week: order.semana_id == week)
            if capacity.free_count(week, exclude_orders=batch) >= len(batch):
                continue
            if week.blocked:
                raise UserError(self.env._("%(week)s está bloqueada: elige otra semana.", week=week.name))
            raise UserError(
                self.env._(
                    "%(week)s está completa: elige otra semana o apunta el pedido a la lista de espera.",
                    week=week.name,
                )
            )

    def _pegote_check_week_change(self, week_id):
        """Mover a otra semana un pedido que ya ocupa hueco exige que quepa en la nueva."""
        week = self.env["pegote.semana"].browse(week_id)
        occupying = self.filtered(
            lambda order: (
                order.semana_id != week
                and (order.pegote_stage in capacity.OCCUPYING_STAGES or order.pegote_has_reservation)
            )
        )
        if not week or not occupying:
            return
        capacity.lock_weeks(week)
        if capacity.free_count(week, exclude_orders=occupying) < len(occupying):
            raise UserError(
                self.env._(
                    "%(week)s no tiene hueco para %(orders)s.",
                    week=week.name,
                    orders=", ".join(occupying.mapped("name")),
                )
            )

    def _pegote_set_reservation(self):
        """Reserva la semana desde que se envía el enlace de pago (P1.14)."""
        if not self:
            return
        until = fields.Datetime.now() + timedelta(hours=self.env.company.pegote_reservation_hours)
        self.with_context(pegote_stage_sync=True).write({"pegote_reserved_until": until})

    def _pegote_release_reservation(self):
        reserved = self.filtered("pegote_reserved_until")
        if not reserved:
            return
        weeks = reserved.semana_id
        reserved.with_context(pegote_stage_sync=True).write({"pegote_reserved_until": False})
        weeks._pegote_notify_waitlist()

    @api.model
    def _cron_pegote_release_reservations(self):
        """Libera las reservas caducadas: el pedido vuelve a «Presupuesto» y el hueco queda libre."""
        expired = self.search(
            [
                ("pegote_stage", "in", capacity.RESERVABLE_STAGES),
                ("pegote_reserved_until", "!=", False),
                ("pegote_reserved_until", "<=", fields.Datetime.now()),
            ]
        )
        for order in expired:
            order._message_log(
                body=self.env._(
                    "La reserva de %(week)s ha caducado sin pago: el hueco queda libre.", week=order.semana_id.name
                )
            )
        unpaid = expired.filtered(lambda order: order.pegote_stage == "pending_payment")
        unpaid._sync_pegote_stage("quote")
        # El enlace ya no cobra (P2.4): el portal lo dice y hay que enviar otro.
        unpaid.with_context(pegote_stage_sync=True).write({"pegote_link_expired": True})
        expired._pegote_release_reservation()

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

    # --- Cobro con tarjeta (H2): enlace, confirmación al pagar y casos de pago ---------------
    # El cobro es el de Odoo con Stripe. El enlace de pago es el del pedido (el cliente no
    # tiene cuenta y entra con su token): en «Pendiente de pago» la página muestra el pago.

    pegote_link_expired = fields.Boolean(
        string="Enlace de pago caducado",
        copy=False,
        readonly=True,
        help="La reserva caducó sin pago: el enlace ya no cobra. Se envía otro para volver a reservar.",
    )
    pegote_payment_url = fields.Char(string="Enlace de pago", compute="_compute_pegote_payment_url")

    def _compute_pegote_payment_url(self):
        for order in self:
            payable = order.id and order.pegote_stage == "pending_payment" and order.pegote_has_reservation
            order.pegote_payment_url = order._pegote_payment_url() if payable and order.access_token else False

    def _pegote_payment_url(self):
        """Dirección del pedido con su token: es la que se le manda al cliente para pagar."""
        self.ensure_one()
        return f"{self.get_base_url()}{self.access_url}?access_token={self.access_token}"

    # --- Enlace de pago (P2.2) ------------------------------------------------------------

    def _pegote_prepare_payment(self):
        """Lo que pide el cobro con tarjeta: pago completo, sin firma y con token para el enlace."""
        if not self:
            return
        for order in self:
            order._portal_ensure_token()
        self.with_context(pegote_stage_sync=True).write(
            {
                "require_payment": True,
                "prepayment_percent": 1.0,
                "require_signature": False,
                "pegote_link_expired": False,
            }
        )

    def action_pegote_payment_link(self):
        """Prepara el enlace de pago: pasa a «Pendiente de pago», que reserva la semana.

        Si el enlace ya está vigente no hace nada. Si la reserva caducó y el cron aún no la
        ha soltado, se suelta y se vuelve a reservar (si la semana sigue teniendo hueco).
        """
        for order in self:
            if order.pegote_stage == "pending_payment" and order.pegote_has_reservation:
                continue
            if order.pegote_stage in ("inquiry", "pending_payment"):
                order.pegote_stage = "quote"
            order.pegote_stage = "pending_payment"
        return True

    def _has_to_be_paid(self):
        # Solo se cobra con el enlace vigente: en «Pendiente de pago» y con la semana reservada.
        return super()._has_to_be_paid() and self.pegote_stage == "pending_payment" and self.pegote_has_reservation

    def _has_to_be_signed(self):
        # El cliente no firma: sin cuenta y sin «Aceptar y firmar», el pedido solo se confirma
        # al pagarse (H2). Una persona del equipo puede seguir confirmándolo a mano.
        return False

    def _get_confirmation_template(self):
        # Correo de Pegote al confirmarse por pago (maqueta 3b · Correo) en lugar del de ventas.
        template = self.env.ref("pegote_art.mail_template_order_confirmed", raise_if_not_found=False)
        return template or super()._get_confirmation_template()

    def _get_pegote_mail_values(self):
        """Textos y líneas del correo de pedido confirmado. El precio sale del pedido, con IVA."""
        self.ensure_one()
        name = payment.first_name(self.partner_id)
        paid = self.currency_id.compare_amounts(self.amount_paid, self.amount_total) >= 0
        week = self._get_pegote_week_range()
        if self.pegote_week_conflict:
            text = self.env._(
                "Hemos recibido el pago. La semana que elegiste se ha llenado mientras tanto: "
                "te escribimos para darte otra."
            )
        elif week:
            text = self.env._(
                "Pintaremos tu cuadro la semana %(week)s y te escribiremos cuando salga del taller.", week=week
            )
            if paid:
                text = self.env._("Hemos recibido el pago. %(text)s", text=text)
        else:
            text = self.env._("Te escribiremos cuando salga del taller.")
            if paid:
                text = self.env._("Hemos recibido el pago. %(text)s", text=text)
        lines = []
        for line in self.order_line.filtered(lambda line: not line.display_type and line.product_id):
            label = line.product_id.name
            if line.product_uom_qty != 1:
                label = self.env._("%(qty)s × %(name)s", qty=int(line.product_uom_qty), name=label)
            lines.append({"label": label, "amount": format_amount(self.env, line.price_total, self.currency_id)})
        return {
            "greeting": self.env._("¡Gracias, %(name)s!", name=name) if name else self.env._("¡Gracias!"),
            "title": self.env._("Tu cuadro está confirmado"),
            "text": text,
            "lines": lines,
            "total": format_amount(self.env, self.amount_total, self.currency_id),
        }

    def _get_pegote_pay_label(self, amount):
        """Texto del botón: «Pagar 589,00 €» (maqueta 3b · Pago)."""
        self.ensure_one()
        return self.env._("Pagar %(amount)s", amount=format_amount(self.env, amount, self.currency_id))

    def _pegote_reserved_until_label(self):
        """«miércoles 16 de diciembre a las 20:43», en la hora de la empresa. Vacío sin reserva.

        Es lo que el asistente le dice al cliente: nunca la fecha en bruto ni en UTC.
        """
        self.ensure_one()
        if not self.pegote_reserved_until:
            return ""
        return format_datetime(
            self.env,
            self.pegote_reserved_until,
            tz=self.env.company.partner_id.tz or "Europe/Madrid",
            dt_format="EEEE d 'de' MMMM 'a las' HH:mm",
            lang_code="es_ES",
        )

    def _get_pegote_payment_notice(self):
        """«Tu semana 52 está reservada hasta el jueves a las 23:59.» (maqueta 3b · Pago)."""
        self.ensure_one()
        if not (self.semana_id and self.pegote_reserved_until):
            return ""
        until = format_datetime(
            self.env,
            self.pegote_reserved_until,
            tz=self.env.company.partner_id.tz or "Europe/Madrid",
            dt_format="EEEE 'a las' HH:mm",
        )
        return self.env._(
            "Tu semana %(number)s está reservada hasta el %(until)s.",
            number=self.semana_id.date_start.isocalendar()[1],
            until=until,
        )

    # --- Resultado del cobro (P2.3, P2.4) ---------------------------------------------------

    def _pegote_conversations(self):
        return self.env["pegote.conversacion"].sudo().search([("order_id", "in", self.ids)])

    def _pegote_notify_paid(self):
        """Pago recibido: mensaje fijo al cliente en su conversación (y por Instagram, si toca).

        La confirmación por correo es la estándar de Odoo al confirmar por pago.
        """
        for order in self:
            text = payment.confirmation_text(order)
            for chat in order._pegote_conversations():
                self.env["pegote.mensaje"].sudo().create(
                    {"conversation_id": chat.id, "role": "assistant", "body": text}
                )
                instagram.deliver(self.env, chat, text)

    def _pegote_payment_failed(self, tx):
        """Pago rechazado: el pedido sigue esperando el pago y una persona habla con el cliente."""
        for order in self.filtered(lambda order: order.pegote_stage == "pending_payment"):
            order._message_log(
                body=self.env._(
                    "El pago con tarjeta no ha salido (%(reason)s). La semana sigue reservada.",
                    reason=tx.state_message or self.env._("sin motivo"),
                )
            )
            escalation.payment_failed(order, detail=tx.reference)

    def _pegote_flag_duplicate_payment(self, tx):
        """Un segundo cobro de un pedido ya pagado no confirma nada: se devuelve a mano."""
        for order in self:
            order._message_log(
                body=self.env._(
                    "Pago duplicado (%(reference)s): el pedido ya estaba pagado. Hay que devolverlo.",
                    reference=tx.reference,
                )
            )
        self._pegote_schedule_once(
            "pegote_art.mail_activity_type_payment_review",
            self.env._("Pago duplicado: devuelve el segundo cobro desde el pago del pedido."),
        )

    def _pegote_refunded(self, refund_tx):
        """Reembolso hecho: si es total y el cuadro no ha salido, se cancela y se libera la semana."""
        source = refund_tx.source_transaction_id
        full = payment.is_full_refund(source)
        for order in self:
            cancellable = order.state != "cancel" and order.pegote_stage not in PEGOTE_NON_CANCELLABLE_STAGES
            if full and cancellable:
                order._message_log(
                    body=self.env._(
                        "Reembolso total (%(reference)s): pedido cancelado y semana libre.",
                        reference=refund_tx.reference,
                    )
                )
                order._action_cancel()
                if order.invoice_ids.filtered(lambda invoice: invoice.state == "posted"):
                    order._pegote_schedule_once(
                        "pegote_art.mail_activity_type_payment_review",
                        self.env._("Reembolso total: haz la factura rectificativa."),
                    )
                continue
            order._message_log(
                body=self.env._(
                    "Reembolso de %(amount)s (%(reference)s). El pedido no se cancela.",
                    amount=format_amount(self.env, abs(refund_tx.amount), refund_tx.currency_id),
                    reference=refund_tx.reference,
                )
            )
            order._pegote_schedule_once(
                "pegote_art.mail_activity_type_payment_review",
                self.env._("Reembolso parcial o de un pedido ya enviado: revisa el pedido y la factura."),
            )
