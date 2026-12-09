import logging

from psycopg2 import IntegrityError

from odoo import fields, models
from odoo.tools import mute_logger

from ..services import instagram

_logger = logging.getLogger(__name__)


class PegoteInstagramEvento(models.Model):
    """Mensaje que Meta ya entregó (P4.2).

    El webhook lo guarda y responde enseguida. La foto se descarga en esa
    misma petición, porque el enlace caduca (P4.3). El cron llama al asistente
    después, fuera de la petición. El ID de Instagram queda en el contacto
    y en la conversación (P4.4). El pedido usa ese mismo contacto. La respuesta
    se envía entonces, si la ventana de 24 horas sigue abierta (P4.5).
    """

    _name = "pegote.instagram.evento"
    _description = "Mensaje entrante de Instagram"
    _order = "id"

    _mid_unique = models.Constraint("UNIQUE(mid)", "Ese mensaje de Instagram ya está guardado.")

    mid = fields.Char(string="ID de Meta", required=True)
    sender_id = fields.Char(string="ID de Instagram", required=True, index=True)
    body = fields.Text(string="Texto")
    has_media = fields.Boolean(string="Trae archivo", default=False)
    media = fields.Text(string="Archivos avisados")
    state = fields.Selection(
        [
            ("pending", "Pendiente del asistente"),
            ("waiting_media", "Solo foto"),
            ("done", "Contestado"),
        ],
        string="Estado",
        required=True,
        default="pending",
        index=True,
    )
    conversation_id = fields.Many2one("pegote.conversacion", string="Conversación", ondelete="set null", index=True)

    def accept_messages(self, messages):
        """Guarda los mensajes nuevos. El que ya estaba no se duplica. No llama al asistente."""
        pending = False
        for item in messages:
            try:
                with mute_logger("odoo.sql_db"), self.env.cr.savepoint():
                    self._accept_one(item)
            except IntegrityError:
                _logger.info("Mensaje de Instagram repetido %s", item["mid"])
                continue
            if item["body"]:
                pending = True
        if pending:
            self.env.ref("pegote_art.ir_cron_instagram_reply").sudo()._trigger()

    def _accept_one(self, item):
        conversation = self._conversation_for(item["sender_id"])
        conversation.instagram_customer_at = instagram.received_at(item.get("timestamp"))
        if item["body"]:
            conversation.store_customer_text(item["body"], author=False)
        event = self.sudo().create(
            {
                "mid": item["mid"],
                "sender_id": item["sender_id"],
                "body": item["body"] or False,
                "has_media": item["has_media"],
                "state": "pending" if item["body"] else "waiting_media",
                "conversation_id": conversation.id,
            }
        )
        if item["media"]:
            instagram.store_photos(self.env, event, item["media"])

    def _conversation_for(self, sender_id):
        """La conversación de ese ID, unida a su contacto.

        Si la conversación ya tenía un contacto sin ID, el ID se queda en ese
        contacto. No se crea otro. Si el ID ya es de otra persona, no se lo quitamos.
        """
        conversations = self.env["pegote.conversacion"].sudo()
        conversation = conversations.search(
            [("channel", "=", "instagram"), ("instagram_user_id", "=", sender_id)],
            order="id desc",
            limit=1,
        )
        partners = self.env["res.partner"].sudo()
        linked = partners.search([("pegote_instagram_user_id", "=", sender_id)], limit=1)
        if conversation and conversation.partner_id:
            current = conversation.partner_id
            if not current.pegote_instagram_user_id and not linked:
                current.write({"pegote_instagram_user_id": sender_id})
            return conversation
        partner = linked or partners._pegote_for_instagram(sender_id)
        if conversation:
            if not conversation.partner_id:
                conversation.partner_id = partner
            return conversation
        return conversations.create(
            {
                "name": f"Instagram {sender_id}",
                "channel": "instagram",
                "instagram_user_id": sender_id,
                "partner_id": partner.id,
            }
        )

    def _cron_pegote_instagram_reply(self):
        """Contesta los mensajes de texto ya guardados. La foto ya está en el aviso."""
        for event in self.search([("state", "=", "pending")], order="id"):
            event._reply()

    def _reply(self):
        self.ensure_one()
        conversation = self.conversation_id
        if conversation and (self.body or "").strip():
            before = len(conversation.message_ids)
            conversation.answer_customer()
            fresh = conversation.message_ids[before:].filtered(lambda message: message.role == "assistant")
            if fresh:
                instagram.deliver(
                    self.env,
                    conversation,
                    fresh[-1].body,
                    with_table=not conversation.instagram_table_sent,
                )
        self.state = "done"
