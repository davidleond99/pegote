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

    Una foto descargada entra en la conversación como mensaje del cliente, con
    la foto pegada, y el asistente contesta igual que a un texto: así sabe que
    ha llegado y la puede guardar en la ficha del monigote.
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
            ("waiting_media", "Sin texto ni foto"),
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
                    event = self._accept_one(item)
            except IntegrityError:
                _logger.info("Mensaje de Instagram repetido %s", item["mid"])
                continue
            pending = pending or event.state == "pending"
        if pending:
            self.env.ref("pegote_art.ir_cron_instagram_reply").sudo()._trigger()

    def _accept_one(self, item):
        conversation = self._conversation_for(item["sender_id"])
        conversation.instagram_customer_at = instagram.received_at(item.get("timestamp"))
        event = self.sudo().create(
            {
                "mid": item["mid"],
                "sender_id": item["sender_id"],
                "body": item["body"] or False,
                "has_media": item["has_media"],
                "state": "waiting_media",
                "conversation_id": conversation.id,
            }
        )
        photos = instagram.store_photos(self.env, event, item["media"]) if item["media"] else None
        if item["body"] or photos:
            conversation.store_customer_text(item["body"], author=False, photos=photos)
            event.state = "pending"
        return event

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
        """Contesta lo ya guardado: una respuesta por conversación, aunque lleguen foto y texto seguidos."""
        pending = self.search([("state", "=", "pending")], order="id")
        for conversation in pending.conversation_id:
            pending.filtered(lambda event, chat=conversation: event.conversation_id == chat)._reply()
        pending.filtered(lambda event: not event.conversation_id).state = "done"

    def _reply(self):
        """Contesta en la conversación de estos avisos, si lo último lo escribió el cliente."""
        self.conversation_id[:1]._answer_pending_customer()
        self.state = "done"
