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
    después, fuera de la petición. El contacto se vincula más adelante (P4.4).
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
        conversations = self.env["pegote.conversacion"].sudo()
        conversation = conversations.search(
            [("channel", "=", "instagram"), ("instagram_user_id", "=", sender_id)],
            order="id desc",
            limit=1,
        )
        if conversation:
            return conversation
        return conversations.create(
            {
                "name": f"Instagram {sender_id}",
                "channel": "instagram",
                "instagram_user_id": sender_id,
            }
        )

    def _cron_pegote_instagram_reply(self):
        """Contesta los mensajes de texto ya guardados. La foto ya está en el aviso."""
        for event in self.search([("state", "=", "pending")], order="id"):
            event._reply()

    def _reply(self):
        self.ensure_one()
        if self.conversation_id and (self.body or "").strip():
            self.conversation_id.answer_customer()
        self.state = "done"
