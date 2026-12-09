from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_datetime

from ..services import escalation
from ..services.engine import reply
from ..services.prompt import TONES

# El simulador es un canal ficticio. Instagram entra por el webhook (P4.2) y usa la misma puerta.
CONVERSATION_CHANNELS = [
    ("simulator", "Simulador"),
    ("instagram", "Instagram"),
]

MESSAGE_ROLES = [
    ("customer", "Cliente"),
    ("assistant", "Asistente"),
]

NEW_CONVERSATION_NAME = "Prueba nueva"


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
    draft_body = fields.Char(string="Mensaje del cliente", copy=False)
    message_ids = fields.One2many("pegote.mensaje", "conversation_id", string="Mensajes", copy=False)
    message_count = fields.Integer(string="Nº de mensajes", compute="_compute_message_count")
    scenario_ids = fields.Many2many("pegote.escenario", string="Escenarios", compute="_compute_scenario_ids")
    prompt_tone = fields.Selection(TONES, string="Tono", compute="_compute_prompt_form", inverse="_inverse_prompt_tone")
    prompt_signature = fields.Char(string="Firma", compute="_compute_prompt_form", inverse="_inverse_prompt_signature")
    prompt_version_label = fields.Char(compute="_compute_prompt_form")
    # Escalado y pausa (P3.9): reflejo del asistente para pintar la columna de la maqueta 3c.
    bot_active = fields.Boolean(string="Asistente activo", compute="_compute_prompt_form")
    handoff_payment = fields.Boolean(compute="_compute_prompt_form")
    handoff_new_theme = fields.Boolean(compute="_compute_prompt_form")
    handoff_custom_size = fields.Boolean(compute="_compute_prompt_form")
    handoff_complaint = fields.Boolean(compute="_compute_prompt_form")
    handoff_full_week = fields.Boolean(compute="_compute_prompt_form")

    @api.depends("message_ids")
    def _compute_message_count(self):
        for conversation in self:
            conversation.message_count = len(conversation.message_ids)

    def _compute_scenario_ids(self):
        scenarios = self.env["pegote.escenario"].search([], limit=100)
        for conversation in self:
            conversation.scenario_ids = scenarios

    def _compute_prompt_form(self):
        prompt = self.env["pegote.prompt"]._current()
        for conversation in self:
            conversation.prompt_tone = prompt.tone
            conversation.prompt_signature = prompt.signature
            conversation.prompt_version_label = prompt.version_label
            conversation.bot_active = prompt.bot_active
            for fname in escalation.CASE_FIELDS.values():
                conversation[fname] = prompt[fname]

    def _inverse_prompt_tone(self):
        prompt = self.env["pegote.prompt"]._current()
        for conversation in self:
            if conversation.prompt_tone and conversation.prompt_tone != prompt.tone:
                prompt.tone = conversation.prompt_tone

    def _inverse_prompt_signature(self):
        prompt = self.env["pegote.prompt"]._current()
        for conversation in self:
            if conversation.prompt_signature != prompt.signature:
                prompt.signature = conversation.prompt_signature

    def web_read(self, specification):
        """Marca el escenario abierto en la primera lectura, sin esperar a un segundo cálculo.

        El cliente arma el contexto del campo antes de conocer el registro, así que
        ``is_loaded`` llegaría apagado. Aquí el id sale del propio registro.
        """
        scenario_spec = specification.get("scenario_ids")
        if len(self) == 1 and scenario_spec and scenario_spec.get("fields"):
            specification = {
                **specification,
                "scenario_ids": {
                    **scenario_spec,
                    "context": {
                        **(scenario_spec.get("context") or {}),
                        "pegote_scenario_id": self.scenario_id.id or False,
                        "pegote_conversation_id": self.id,
                    },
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

    def action_send(self):
        """Envía el borrador como cliente y guarda la respuesta del motor."""
        self.ensure_one()
        self.post_customer_text(self.draft_body)
        self.draft_body = False

    def post_customer_text(self, text):
        """Guarda lo que escribe el cliente y responde el motor.

        El simulador lo hace en el momento. Instagram guarda en el webhook y responde
        después, con ``answer_customer``, para no retener la petición de Meta.
        """
        self.ensure_one()
        self.store_customer_text(text)
        return self.answer_customer()

    def store_customer_text(self, text, author=True):
        """Guarda un mensaje del cliente. Sin autor si llega de Instagram (nadie del equipo lo escribió)."""
        self.ensure_one()
        body = (text or "").strip()
        if not body:
            raise UserError(self.env._("Escribe el mensaje del cliente antes de enviarlo."))
        return self.env["pegote.mensaje"].create(
            {
                "conversation_id": self.id,
                "role": "customer",
                "body": body,
                "user_id": self.env.user.id if author else False,
            }
        )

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

    def action_set_prompt_tone(self):
        """Tono del asistente (P3.4). Lo guarda el administrador; no publica una versión."""
        self.ensure_one()
        self.env["pegote.prompt"]._current().set_tone(self.env.context.get("pegote_tone"))
        return {"type": "ir.actions.client", "tag": "soft_reload"}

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
        """Devuelve la conversación al asistente: vuelve a contestar él."""
        self.write({"handed_off": False, "handoff_reason": False})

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
    user_id = fields.Many2one("res.users", string="Escrito por", index=True)
    meta = fields.Char(compute="_compute_meta")

    @api.constrains("body")
    def _check_body(self):
        for message in self:
            # False lo rechaza la columna. Aquí solo el texto que es espacios.
            if message.body and not message.body.strip():
                raise ValidationError(self.env._("El mensaje no puede estar vacío."))

    @api.depends("role", "create_date")
    def _compute_meta(self):
        now = fields.Datetime.now()
        for message in self:
            who = "Cliente" if message.role == "customer" else "Asistente"
            created = message.create_date
            if not created or (now - created).total_seconds() < 3600:
                when = "ahora"
            else:
                when = format_datetime(self.env, created, dt_format="short")
            message.meta = f"{who} · {when}"
