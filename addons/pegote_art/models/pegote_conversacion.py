from datetime import timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date, format_datetime

from ..services import escalation, instagram
from ..services.engine import reply

# El simulador es un canal ficticio. Instagram entra por el webhook (P4.2) y usa la misma puerta.
CONVERSATION_CHANNELS = [
    ("simulator", "Simulador"),
    ("instagram", "Instagram"),
]

MESSAGE_ROLES = [
    ("customer", "Cliente"),
    ("assistant", "Asistente"),
    ("agent", "Equipo"),
]

NEW_CONVERSATION_NAME = "Prueba nueva"
# Motivo cuando una persona toma una conversación que el asistente aún llevaba.
TAKEN_REASON = "La ha tomado una persona"


class PegoteConversacion(models.Model):
    """Conversación de prueba del asistente (P3.2).

    Se escribe como el cliente y responde ``services.engine.reply``, la misma
    función que usará Instagram. Los escenarios guardan las frases del cliente
    y se vuelven a pasar por esa función.
    """

    _name = "pegote.conversacion"
    _description = "Conversación del asistente"
    _order = "write_date desc, id desc"

    name = fields.Char(string="Nombre", required=True, default=NEW_CONVERSATION_NAME)
    channel = fields.Selection(
        CONVERSATION_CHANNELS,
        string="Canal",
        required=True,
        default="simulator",
        index=True,
        help="El simulador es un canal ficticio. Instagram usa el mismo asistente.",
    )
    instagram_user_id = fields.Char(string="ID de Instagram", index=True, copy=False)
    instagram_customer_at = fields.Datetime(string="Último mensaje del cliente", copy=False)
    instagram_table_sent = fields.Boolean(string="Tabla de precios enviada", default=False, copy=False)
    scenario_id = fields.Many2one("pegote.escenario", string="Escenario", ondelete="set null", index=True)
    partner_id = fields.Many2one("res.partner", string="Cliente", ondelete="set null", index=True)
    order_id = fields.Many2one("sale.order", string="Pedido", ondelete="set null", index=True, copy=False)
    handed_off = fields.Boolean(string="Pasada a una persona", default=False, copy=False)
    handoff_reason = fields.Text(string="Motivo del escalado", copy=False)
    guard_strikes = fields.Integer(string="Mensajes bloqueados", default=0, copy=False)
    assignee_id = fields.Many2one("res.users", string="La atiende", copy=False, index=True)
    draft_body = fields.Char(string="Mensaje del cliente", copy=False)
    reply_body = fields.Char(string="Respuesta", copy=False)
    message_ids = fields.One2many("pegote.mensaje", "conversation_id", string="Mensajes", copy=False)
    message_count = fields.Integer(string="Nº de mensajes", compute="_compute_message_count")
    prompt_signature = fields.Char(string="Firma", compute="_compute_prompt_form", inverse="_inverse_prompt_signature")
    prompt_version_label = fields.Char(compute="_compute_prompt_form")
    # Escalado y pausa (P3.9): reflejo del asistente para pintar la columna de la maqueta 3c.
    bot_active = fields.Boolean(string="Asistente activo", compute="_compute_prompt_form")
    handoff_payment = fields.Boolean(compute="_compute_prompt_form")
    handoff_new_theme = fields.Boolean(compute="_compute_prompt_form")
    handoff_custom_size = fields.Boolean(compute="_compute_prompt_form")
    handoff_complaint = fields.Boolean(compute="_compute_prompt_form")
    handoff_full_week = fields.Boolean(compute="_compute_prompt_form")
    # Bandeja (P4.6). La lista y el pedido se calculan al abrir la pantalla.
    inbox_ids = fields.Many2many("pegote.conversacion", string="Bandeja", compute="_compute_inbox")
    inbox_filter = fields.Selection(
        [("needs", "Te necesitan"), ("all", "Todas")],
        compute="_compute_inbox",
    )
    is_current = fields.Boolean(compute="_compute_is_current")
    is_mine = fields.Boolean(compute="_compute_attendance")
    can_reply = fields.Boolean(compute="_compute_attendance")
    inbox_name = fields.Char(compute="_compute_inbox_card")
    inbox_initial = fields.Char(compute="_compute_inbox_card")
    inbox_preview = fields.Char(compute="_compute_inbox_card")
    inbox_when = fields.Char(compute="_compute_inbox_card")
    attendance_line = fields.Char(compute="_compute_attendance")
    handoff_note = fields.Char(compute="_compute_attendance")
    order_ref = fields.Char(compute="_compute_order_panel")
    order_title = fields.Char(compute="_compute_order_panel")
    order_detail = fields.Char(compute="_compute_order_panel")
    order_stage_label = fields.Char(compute="_compute_order_panel")
    order_stage_tone = fields.Char(compute="_compute_order_panel")
    order_hold = fields.Char(compute="_compute_order_panel")
    order_image = fields.Image(related="order_id.tematica_id.image_128", store=False)
    currency_id = fields.Many2one(related="order_id.currency_id", store=False)
    order_total = fields.Monetary(related="order_id.amount_total", currency_field="currency_id", store=False)

    @api.depends_context("pegote_inbox")
    def _compute_inbox(self):
        mode = "all" if self.env.context.get("pegote_inbox") == "all" else "needs"
        domain = [("channel", "=", "instagram")]
        if mode == "needs":
            domain.append(("handed_off", "=", True))
        rows = self.search(domain, order="write_date desc, id desc", limit=100)
        for conversation in self:
            conversation.inbox_filter = mode
            conversation.inbox_ids = rows

    @api.depends_context("pegote_conversation_id")
    def _compute_is_current(self):
        current = self.env.context.get("pegote_conversation_id") or False
        if isinstance(current, (list, tuple)):
            current = current[0] if current else False
        try:
            current = int(current) if current else False
        except (TypeError, ValueError):
            current = False
        for conversation in self:
            conversation.is_current = bool(current) and conversation.id == current

    @api.depends("partner_id.name", "name", "message_ids.body", "message_ids.create_date")
    def _compute_inbox_card(self):
        for conversation in self:
            partner = conversation.partner_id
            label = (partner.name or "").strip() if partner else ""
            conversation.inbox_name = label or conversation.name or ""
            conversation.inbox_initial = (conversation.inbox_name[:1] or "?").upper()
            last = conversation.message_ids[-1:]
            preview = (last.body or "").replace("\n", " ").strip()
            conversation.inbox_preview = preview
            conversation.inbox_when = conversation._short_when(last.create_date)

    @api.depends("assignee_id", "handed_off", "handoff_reason", "instagram_customer_at")
    @api.depends_context("uid")
    def _compute_attendance(self):
        user = self.env.user
        taken = self.env._(TAKEN_REASON)
        now = fields.Datetime.now()
        for conversation in self:
            conversation.is_mine = bool(conversation.assignee_id) and conversation.assignee_id == user
            conversation.can_reply = bool(instagram.delivery_mode(conversation.instagram_customer_at, now, True))
            if conversation.is_mine:
                tail = self.env._("la estás atendiendo tú")
            elif conversation.assignee_id:
                tail = self.env._("la atiende %s", conversation.assignee_id.name)
            elif conversation.handed_off:
                tail = self.env._("te la ha pasado el asistente")
            else:
                tail = self.env._("la atiende el asistente")
            conversation.attendance_line = self.env._("Instagram · %s", tail)
            if not conversation.handed_off:
                conversation.handoff_note = False
            elif conversation.handoff_reason == taken:
                conversation.handoff_note = self.env._("Has tomado la conversación")
            else:
                conversation.handoff_note = self.env._("El asistente te ha pasado la conversación")

    @api.depends(
        "order_id",
        "order_id.name",
        "order_id.tematica_id",
        "order_id.pegote_size",
        "order_id.pegote_frame",
        "order_id.pegote_monigote_qty",
        "order_id.semana_id",
        "order_id.pegote_stage",
        "order_id.pegote_reserved_until",
    )
    def _compute_order_panel(self):
        for conversation in self:
            order = conversation.order_id
            if not order:
                conversation.order_ref = False
                conversation.order_title = False
                conversation.order_detail = False
                conversation.order_stage_label = False
                conversation.order_stage_tone = False
                conversation.order_hold = False
                continue
            conversation.order_ref = self.env._("Pedido %s", order.name)
            conversation.order_title = conversation._order_title(order)
            conversation.order_detail = conversation._order_detail(order)
            stage = order._get_pegote_portal_stage()
            conversation.order_stage_label = stage["label"]
            conversation.order_stage_tone = stage["tone"]
            until = order.pegote_reserved_until
            if until and until >= fields.Datetime.now():
                when = format_datetime(self.env, until, dt_format="EEEE HH:mm")
                conversation.order_hold = self.env._("Reserva hasta el %s", when)
            else:
                conversation.order_hold = False

    def _order_title(self, order):
        size_name = ""
        if order.pegote_size:
            label = dict(order._fields["pegote_size"]._description_selection(order.env))[order.pegote_size]
            size_name = label.partition(" (")[0]
        title = " · ".join(part for part in (order.tematica_id.name, size_name) if part)
        return title or order.name

    def _order_detail(self, order):
        parts = []
        quantity = order.pegote_monigote_qty or 0
        if quantity == 1:
            parts.append(self.env._("1 monigote"))
        elif quantity:
            parts.append(self.env._("%(count)s monigotes", count=quantity))
        if order.pegote_size or order.tematica_id or quantity:
            parts.append(self.env._("con marco") if order.pegote_frame else self.env._("sin marco"))
        week = order.semana_id
        if week and week.date_start:
            parts.append(self.env._("semana %s", week.date_start.isocalendar()[1]))
        return " · ".join(parts)

    def _short_when(self, when):
        if not when:
            return ""
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        local = fields.Datetime.context_timestamp(self, when)
        if local.date() == now.date():
            return local.strftime("%H:%M")
        if local.date() == now.date() - timedelta(days=1):
            return self.env._("Ayer")
        if (now.date() - local.date()).days < 7:
            return format_date(self.env, local.date(), date_format="EEE")
        return format_date(self.env, local.date(), date_format="d MMM")

    @api.depends("message_ids")
    def _compute_message_count(self):
        for conversation in self:
            conversation.message_count = len(conversation.message_ids)

    def _compute_prompt_form(self):
        prompt = self.env["pegote.prompt"]._current()
        for conversation in self:
            conversation.prompt_signature = prompt.signature
            conversation.prompt_version_label = prompt.version_label
            conversation.bot_active = prompt.bot_active
            for fname in escalation.CASE_FIELDS.values():
                conversation[fname] = prompt[fname]

    def _inverse_prompt_signature(self):
        prompt = self.env["pegote.prompt"]._current()
        for conversation in self:
            if conversation.prompt_signature != prompt.signature:
                prompt.signature = conversation.prompt_signature

    def web_read(self, specification):
        """La bandeja necesita saber qué conversación está abierta y qué filtro usa."""
        if len(self) != 1:
            return super().web_read(specification)
        specification = dict(specification)
        inbox_spec = specification.get("inbox_ids")
        if inbox_spec and inbox_spec.get("fields"):
            specification["inbox_ids"] = {
                **inbox_spec,
                "context": {
                    **(inbox_spec.get("context") or {}),
                    "pegote_conversation_id": self.id,
                    "pegote_inbox": self.env.context.get("pegote_inbox") or "needs",
                },
            }
        return super().web_read(specification)

    def _action_open(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Asistente"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            # La barra lateral marca «Asistente» (no es la acción del menú, que es de servidor).
            "context": {"pegote_menu": "pegote_art.menu_pegote_simulator"},
        }

    @api.model
    def action_open_simulator(self):
        """Abre la prueba más reciente, o una nueva si todavía no hay ninguna."""
        simulator = [("channel", "=", "simulator")]
        conversation = self.search([*simulator, ("message_ids", "!=", False)], limit=1)
        if not conversation:
            conversation = self.search(simulator, limit=1)
        if not conversation:
            conversation = self.create({})
        return conversation._action_open()

    def action_new(self):
        """Empieza una prueba vacía. Si la última no se usó, la reutiliza."""
        reusable = self.search(
            [("channel", "=", "simulator"), ("message_ids", "=", False), ("draft_body", "in", [False, ""])],
            limit=1,
        )
        conversation = reusable or self.create({})
        if conversation.name != NEW_CONVERSATION_NAME or conversation.scenario_id:
            conversation.write({"name": NEW_CONVERSATION_NAME, "scenario_id": False, "draft_body": False})
        return conversation._action_open()

    def action_open_list(self):
        return self.env["ir.actions.act_window"]._for_xml_id("pegote_art.action_pegote_conversacion")

    def action_open_scenarios(self):
        return self.env["ir.actions.act_window"]._for_xml_id("pegote_art.action_pegote_escenario")

    def send_simulator_text(self, text):
        """Compositor del simulador, paso 1: guarda el mensaje sin esperar al motor.

        Va separado de la respuesta para que el mensaje se vea al momento y,
        mientras tanto, el asistente aparezca escribiendo.
        """
        self.ensure_one()
        self._check_simulator()
        self.store_customer_text(text)
        return True

    def answer_simulator(self):
        """Compositor del simulador, paso 2: responde el motor al último mensaje del cliente."""
        self.ensure_one()
        self._check_simulator()
        if self.message_ids[-1:].role != "customer":
            return False
        self.answer_customer()
        return True

    def _check_simulator(self):
        if self.channel != "simulator":
            raise UserError(self.env._("Esto solo se puede hacer en una prueba del asistente."))

    def post_customer_text(self, text):
        """Guarda lo que escribe el cliente y responde el motor.

        El simulador lo hace en el momento. Instagram guarda en el webhook y responde
        después, con ``answer_customer``, para no retener la petición de Meta.
        """
        self.ensure_one()
        self.store_customer_text(text)
        return self.answer_customer()

    def store_customer_text(self, text, author=True, photos=None):
        """Guarda un mensaje del cliente. Sin autor si llega de Instagram (nadie del equipo lo escribió).

        Las fotos van pegadas al mensaje. Una foto sin texto se guarda como «📷 Foto».
        """
        self.ensure_one()
        body = (text or "").strip()
        if not body and photos:
            body = self.env._("📷 Foto") if len(photos) == 1 else self.env._("📷 %(count)s fotos", count=len(photos))
        if not body:
            raise UserError(self.env._("Escribe el mensaje del cliente antes de enviarlo."))
        return self.env["pegote.mensaje"].create(
            {
                "conversation_id": self.id,
                "role": "customer",
                "body": body,
                "user_id": self.env.user.id if author else False,
                "photo_ids": [Command.set(photos.ids)] if photos else False,
            }
        )

    def _customer_photos(self):
        """Fotos que ha mandado el cliente en esta conversación."""
        self.ensure_one()
        return self.message_ids.filtered(lambda message: message.role == "customer").photo_ids

    def answer_customer(self):
        """Respuesta del motor al último mensaje del cliente."""
        self.ensure_one()
        answer = (reply(self) or "").strip()
        if answer:
            self.env["pegote.mensaje"].create({"conversation_id": self.id, "role": "assistant", "body": answer})
        return self.message_ids

    def action_open_save_scenario(self):
        self.ensure_one()
        if not self.message_ids.filtered(lambda message: message.role == "customer"):
            raise UserError(self.env._("Escribe al menos un mensaje del cliente antes de guardar el escenario."))
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Guardar escenario"),
            "res_model": "pegote.escenario.save",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_conversation_id": self.id,
                "default_name": self._suggested_scenario_name(),
            },
        }

    def save_as_scenario(self, name):
        """Guarda las frases del cliente, en orden. La respuesta no se guarda: la vuelve a dar el motor."""
        self.ensure_one()
        title = (name or "").strip()
        if not title:
            raise UserError(self.env._("Ponle un nombre al escenario."))
        lines = self.message_ids.filtered(lambda message: message.role == "customer")
        if not lines:
            raise UserError(self.env._("Escribe al menos un mensaje del cliente antes de guardar el escenario."))
        last = self.env["pegote.escenario"].search([], order="sequence desc, id desc", limit=1)
        return self.env["pegote.escenario"].create(
            {
                "name": title,
                "sequence": (last.sequence or 0) + 10,
                "line_ids": [
                    Command.create({"sequence": index * 10, "body": line.body})
                    for index, line in enumerate(lines, start=1)
                ],
            }
        )

    def action_set_bot_active(self):
        """Asistente activo (P3.9): lo cambia el administrador para todas las conversaciones."""
        self.ensure_one()
        self.env["pegote.prompt"]._current().set_bot_active(self.env.context.get("pegote_bot_active"))
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def action_toggle_handoff(self):
        """Enciende o apaga un caso de «Te pasa la conversación cuando…» (P3.9)."""
        self.ensure_one()
        self.env["pegote.prompt"]._current().toggle_handoff(self.env.context.get("pegote_handoff"))
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def action_resume_assistant(self):
        """Devuelve la conversación al asistente: vuelve a contestar él.

        En Instagram, si el cliente se quedó esperando, le contesta ahora.
        """
        waiting = self.filtered(lambda conversation: conversation.channel == "instagram")
        self.write({"handed_off": False, "handoff_reason": False, "assignee_id": False, "guard_strikes": 0})
        for conversation in waiting:
            conversation._answer_pending_customer()
        if len(self) == 1 and self.channel == "instagram":
            return self._action_open_inbox("all")

    @api.model
    def action_open_inbox(self):
        """Abre la bandeja: primero quien espera a una persona, si no la última."""
        instagram_channel = [("channel", "=", "instagram")]
        conversation = self.search([*instagram_channel, ("handed_off", "=", True)], limit=1)
        mode = "needs"
        if not conversation:
            conversation = self.search(instagram_channel, limit=1)
            mode = "all"
        if not conversation:
            return self.env["ir.actions.act_window"]._for_xml_id("pegote_art.action_pegote_inbox_empty")
        return conversation._action_open_inbox(mode)

    def action_open_in_inbox(self):
        self.ensure_one()
        return self._action_open_inbox(self._inbox_mode())

    def action_show_needs(self):
        self.ensure_one()
        return self._action_open_inbox("needs")

    def action_show_all(self):
        self.ensure_one()
        return self._action_open_inbox("all")

    def action_take(self):
        """La conversación pasa a quien la toma y el asistente deja de contestar."""
        self.ensure_one()
        if self.channel != "instagram":
            raise UserError(self.env._("Solo se toma una conversación de Instagram."))
        values = {"assignee_id": self.env.user.id, "handed_off": True}
        if not (self.handoff_reason or "").strip():
            values["handoff_reason"] = self.env._(TAKEN_REASON)
        self.write(values)
        self._finish_take_request()
        return self._action_open_inbox("needs")

    def action_reply(self):
        """Guarda la respuesta de la persona y la manda a Instagram, si la ventana sigue abierta."""
        self.ensure_one()
        if self.channel != "instagram":
            raise UserError(self.env._("Esta respuesta es para una conversación de Instagram."))
        if not self.handed_off or self.assignee_id != self.env.user:
            raise UserError(self.env._("Toma la conversación antes de responder."))
        body = (self.reply_body or "").strip()
        if not body:
            raise UserError(self.env._("Escribe la respuesta antes de enviarla."))
        if not instagram.delivery_mode(self.instagram_customer_at, fields.Datetime.now(), True):
            raise UserError(
                self.env._("Ya no se puede escribir por Instagram: han pasado más de 7 días desde su último mensaje.")
            )
        # Primero Meta: si lo rechaza, no queda un mensaje que el cliente no ha visto.
        # Sin token (local) se guarda igual y no hay llamada.
        if instagram.access_token():
            sent = instagram.deliver(self.env, self, body, human=True)
            if "text" not in sent:
                raise UserError(self.env._("Instagram no ha aceptado el mensaje. No se ha enviado."))
        self.env["pegote.mensaje"].create(
            {
                "conversation_id": self.id,
                "role": "agent",
                "body": body,
                "user_id": self.env.user.id,
            }
        )
        self.reply_body = False
        return self._action_open_inbox(self._inbox_mode())

    def action_open_order(self):
        self.ensure_one()
        if not self.order_id:
            raise UserError(self.env._("Esta conversación todavía no tiene pedido."))
        return {
            "type": "ir.actions.act_window",
            "name": self.order_id.name,
            "res_model": "sale.order",
            "res_id": self.order_id.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }

    def _answer_pending_customer(self):
        """Si lo último lo escribió el cliente, el asistente le contesta y se envía."""
        self.ensure_one()
        last = self.message_ids[-1:]
        if not last or last.role != "customer":
            return
        before = set(self.message_ids.ids)
        self.answer_customer()
        fresh = self.message_ids.filtered(lambda message: message.id not in before and message.role == "assistant")
        if fresh:
            instagram.deliver(
                self.env,
                self,
                fresh[-1].body,
                with_table=not self.instagram_table_sent,
            )

    def _finish_take_request(self):
        """Cierra el aviso «Tomar la conversación» del pedido: ya hay alguien."""
        self.ensure_one()
        order = self.order_id
        if not order:
            return
        activity_type = self.env.ref("pegote_art.mail_activity_type_handoff")
        pending = order.activity_ids.filtered(lambda activity: activity.activity_type_id == activity_type)
        if pending:
            pending.action_feedback(feedback=self.env._("Conversación tomada"))

    def _inbox_mode(self):
        return "all" if self.env.context.get("pegote_inbox") == "all" else "needs"

    def _action_open_inbox(self, mode):
        self.ensure_one()
        view = self.env.ref("pegote_art.view_pegote_conversacion_inbox")
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Conversaciones"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(view.id, "form")],
            "target": "current",
            "context": {"pegote_inbox": mode, "pegote_menu": "pegote_art.menu_pegote_inbox"},
        }

    def action_open_prompt(self):
        self.ensure_one()
        return self.env["pegote.prompt"]._current().action_open_form()

    def action_publish_prompt(self):
        self.ensure_one()
        return self.env["pegote.prompt"]._current().action_publish()

    def _suggested_scenario_name(self):
        line = self.message_ids.filtered(lambda message: message.role == "customer")[:1]
        text = (line.body or self.name or "Escenario").strip()
        if len(text) <= 40:
            return text
        return f"{text[:39]}…"


class PegoteMensaje(models.Model):
    """Un turno de la conversación: lo escribe el cliente o el asistente."""

    _name = "pegote.mensaje"
    _description = "Mensaje de la conversación"
    _order = "id"

    conversation_id = fields.Many2one("pegote.conversacion", required=True, ondelete="cascade", index=True)
    role = fields.Selection(MESSAGE_ROLES, string="Quién", required=True)
    body = fields.Text(string="Mensaje", required=True)
    # El filtro no lo dejó pasar: no se le enseña al asistente (``services.guard``).
    blocked = fields.Boolean(string="Bloqueado", default=False, copy=False)
    # Fotos que mandó el cliente con este mensaje (Instagram). Se ven en la bandeja.
    photo_ids = fields.Many2many(
        "ir.attachment",
        "pegote_mensaje_photo_rel",
        "mensaje_id",
        "attachment_id",
        string="Fotos",
        copy=False,
    )
    user_id = fields.Many2one("res.users", string="Escrito por", index=True)
    meta = fields.Char(compute="_compute_meta")

    @api.constrains("body")
    def _check_body(self):
        for message in self:
            # False lo rechaza la columna. Aquí solo el texto que es espacios.
            if message.body and not message.body.strip():
                raise ValidationError(self.env._("El mensaje no puede estar vacío."))

    @api.depends("role", "create_date", "user_id", "conversation_id.partner_id.name")
    def _compute_meta(self):
        for message in self:
            message.meta = f"{message._who()} · {message.conversation_id._short_when(message.create_date)}"

    def _who(self):
        self.ensure_one()
        if self.role == "agent":
            return self.user_id.name or self.env._("Equipo")
        if self.role == "assistant":
            return self.env._("Asistente")
        partner = self.conversation_id.partner_id
        name = (partner.name or "").strip() if partner else ""
        return name.split()[0] if name else self.env._("Cliente")
