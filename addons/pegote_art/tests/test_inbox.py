"""Bandeja y toma humana (P4.6): ver, tomar, responder y devolver al asistente.

Ningún test llama a Meta. El envío se sustituye por una función que guarda el cuerpo.
"""

import os
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.pegote_art.services import instagram, llm

from .common import PegoteCase


@tagged("post_install", "-at_install", "pegote")
class TestInbox(PegoteCase):
    def _instagram(self, sender="ig-ana", name="Ana Beltrán", **values):
        partner = self.env["res.partner"].create({"name": name, "pegote_instagram_user_id": sender})
        return self.env["pegote.conversacion"].create(
            {
                "name": f"Instagram {sender}",
                "channel": "instagram",
                "instagram_user_id": sender,
                "instagram_customer_at": fields.Datetime.now(),
                "partner_id": partner.id,
                **values,
            }
        )

    def test_the_inbox_opens_whoever_is_waiting_for_a_person(self):
        self.assertEqual(
            self.env["pegote.conversacion"].action_open_inbox()["view_mode"],
            "list",
        )
        quiet = self._instagram(sender="ig-marta", name="Marta Ruiz")
        waiting = self._instagram(sender="ig-ana")
        waiting.write({"handed_off": True, "handoff_reason": "Hay una queja"})
        quiet.write({"name": "Instagram ig-marta"})
        action = self.env["pegote.conversacion"].action_open_inbox()
        self.assertEqual(action["res_id"], waiting.id)
        self.assertEqual(action["context"]["pegote_inbox"], "needs")
        self.assertIn(waiting, waiting.inbox_ids)
        self.assertNotIn(quiet, waiting.inbox_ids)
        self.assertIn(quiet, waiting.with_context(pegote_inbox="all").inbox_ids)

    def test_without_anyone_waiting_it_opens_the_latest_of_all(self):
        self._instagram(sender="ig-vieja", name="Lucía")
        latest = self._instagram(sender="ig-nueva", name="Pablo")
        action = self.env["pegote.conversacion"].action_open_inbox()
        self.assertEqual(action["res_id"], latest.id)
        self.assertEqual(action["context"]["pegote_inbox"], "all")

    def test_inbox_screens_say_their_menu(self):
        """La barra lateral marca «Conversaciones»: el menú abre una acción de servidor."""
        menu = "pegote_art.menu_pegote_inbox"
        empty = self.env["pegote.conversacion"].action_open_inbox()
        self.assertIn(menu, str(empty["context"]))
        conversation = self._instagram()
        self.assertEqual(self.env["pegote.conversacion"].action_open_inbox()["context"]["pegote_menu"], menu)
        for action in (conversation.action_show_needs(), conversation.action_show_all()):
            self.assertEqual(action["context"]["pegote_menu"], menu)
        self.env.ref(menu)

    def test_the_open_row_is_marked_on_the_first_read(self):
        current = self._instagram()
        other = self._instagram(sender="ig-otro", name="Javier Soto")
        current.write({"handed_off": True, "handoff_reason": "Queja"})
        other.write({"handed_off": True, "handoff_reason": "Medida"})
        values = current.web_read({"inbox_ids": {"fields": {"is_current": {}}}})[0]
        marked = [row["id"] for row in values["inbox_ids"] if row["is_current"]]
        self.assertEqual(marked, [current.id])
        self.assertEqual(current.inbox_name, "Ana Beltrán")
        self.assertEqual(current.inbox_initial, "A")

    def test_taking_assigns_the_agent_and_pauses_the_assistant(self):
        conversation = self._instagram()
        order = self._order()
        conversation.order_id = order
        order.pegote_hand_off("Hay una queja")
        conversation.write({"handed_off": True, "handoff_reason": "Hay una queja"})
        conversation.with_user(self.agent).action_take()
        self.assertEqual(conversation.assignee_id, self.agent)
        self.assertTrue(conversation.handed_off)
        self.assertEqual(conversation.handoff_reason, "Hay una queja")
        self.assertEqual(conversation.handoff_note, "El asistente te ha pasado la conversación")
        self.assertIn("la estás atendiendo tú", conversation.with_user(self.agent).attendance_line)
        self.assertIn(self.agent.name, conversation.with_user(self.admin).attendance_line)
        self.assertFalse(self._activities(order, "pegote_art.mail_activity_type_handoff"))

    def test_taking_a_live_one_says_a_person_has_it(self):
        conversation = self._instagram()
        conversation.with_user(self.agent).action_take()
        self.assertEqual(conversation.handoff_reason, "La ha tomado una persona")
        self.assertEqual(conversation.handoff_note, "Has tomado la conversación")
        simulator = self.env["pegote.conversacion"].create({"name": "Prueba"})
        with self.assertRaises(UserError):
            simulator.action_take()

    def test_reply_goes_out_as_the_person_who_took_it(self):
        conversation = self._instagram().with_user(self.agent)
        conversation.store_customer_text("El enlace falla", author=False)
        conversation.instagram_customer_at = fields.Datetime.now() - timedelta(hours=30)
        conversation.action_take()
        conversation.reply_body = "Te escribo yo"
        sent = []

        def fake_post(payload):
            sent.append(payload)
            return "out-1"

        with (
            patch.dict(os.environ, {instagram.ACCESS_TOKEN_ENV: "pagina-prueba"}),
            patch("odoo.addons.pegote_art.services.instagram.post", fake_post),
        ):
            conversation.action_reply()
        self.assertEqual(conversation.message_ids.mapped("role"), ["customer", "agent"])
        self.assertEqual(conversation.message_ids.filtered(lambda message: message.role == "agent").user_id, self.agent)
        self.assertFalse(conversation.reply_body)
        self.assertEqual(sent[0]["messaging_type"], "MESSAGE_TAG")
        self.assertEqual(sent[0]["tag"], "HUMAN_AGENT")
        self.assertEqual(sent[0]["message"]["text"], "Te escribo yo")
        history = llm.history(conversation)
        self.assertEqual(
            history,
            [
                {"role": "user", "content": "El enlace falla"},
                {"role": "assistant", "content": "Te escribo yo"},
            ],
        )

    def test_inside_the_day_a_person_still_sends_a_normal_reply(self):
        conversation = self._instagram().with_user(self.agent)
        conversation.action_take()
        conversation.reply_body = "Sigo aquí"
        sent = []
        with (
            patch.dict(os.environ, {instagram.ACCESS_TOKEN_ENV: "pagina-prueba"}),
            patch("odoo.addons.pegote_art.services.instagram.post", lambda payload: sent.append(payload) or "out-2"),
        ):
            conversation.action_reply()
        self.assertEqual(sent[0]["messaging_type"], "RESPONSE")
        self.assertNotIn("tag", sent[0])

    def test_reply_is_kept_when_there_is_no_token(self):
        conversation = self._instagram().with_user(self.agent)
        conversation.action_take()
        conversation.reply_body = "En local"
        env = {instagram.ACCESS_TOKEN_ENV: ""}
        with patch.dict(os.environ, env, clear=False), patch("odoo.addons.pegote_art.services.instagram.post") as post:
            conversation.action_reply()
        post.assert_not_called()
        self.assertEqual(conversation.message_ids.body, "En local")

    def test_a_rejected_reply_is_not_kept(self):
        conversation = self._instagram().with_user(self.agent)
        conversation.action_take()
        conversation.reply_body = "No sale"
        with (
            patch.dict(os.environ, {instagram.ACCESS_TOKEN_ENV: "pagina-prueba"}),
            patch("odoo.addons.pegote_art.services.instagram.post", return_value=None),
            self.assertRaises(UserError),
        ):
            conversation.action_reply()
        self.assertFalse(conversation.message_ids)

    def test_you_cannot_reply_until_you_take_it_or_after_seven_days(self):
        conversation = self._instagram()
        conversation.reply_body = "Hola"
        with self.assertRaises(UserError):
            conversation.with_user(self.agent).action_reply()
        conversation.with_user(self.agent).action_take()
        with self.assertRaises(UserError):
            conversation.with_user(self.admin).action_reply()
        conversation.instagram_customer_at = fields.Datetime.now() - timedelta(days=7, seconds=1)
        conversation.reply_body = "Tarde"
        with self.assertRaises(UserError):
            conversation.with_user(self.agent).action_reply()
        self.assertFalse(conversation.message_ids)
        self.assertFalse(conversation.with_user(self.agent).can_reply)

    def test_while_a_person_has_it_the_assistant_waits_and_answers_when_it_comes_back(self):
        conversation = self._instagram()
        conversation.store_customer_text("El enlace me da error", author=False)
        conversation.write({"handed_off": True, "handoff_reason": "Falla un pago", "assignee_id": self.agent.id})
        before = conversation.message_ids.ids
        conversation.answer_customer()
        self.assertEqual(conversation.message_ids.ids, before)
        with (
            patch("odoo.addons.pegote_art.models.pegote_conversacion.reply", return_value="Ya lo miro yo"),
            patch("odoo.addons.pegote_art.services.instagram.deliver", return_value=["text"]) as sent,
        ):
            conversation.action_resume_assistant()
        self.assertFalse(conversation.handed_off)
        self.assertFalse(conversation.assignee_id)
        self.assertEqual(conversation.message_ids[-1].body, "Ya lo miro yo")
        sent.assert_called_once()
        self.assertFalse(sent.call_args.kwargs.get("human"))
        simulator = self.env["pegote.conversacion"].create(
            {"name": "Prueba", "handed_off": True, "handoff_reason": "Queja"}
        )
        with patch("odoo.addons.pegote_art.services.instagram.deliver") as untouched:
            simulator.action_resume_assistant()
        untouched.assert_not_called()
        self.assertFalse(simulator.handed_off)

    def test_the_order_panel_uses_the_piece_the_customer_asked_for(self):
        theme = self.env["pegote.tematica"].search([], limit=1)
        week = self._week()
        order = self._order(
            tematica_id=theme.id,
            pegote_size="large_plus",
            pegote_frame=True,
            semana_id=week.id,
            pegote_monigote_qty=4,
        )
        self._send_payment_link(order)
        conversation = self._instagram()
        conversation.order_id = order
        self.assertEqual(conversation.order_ref, f"Pedido {order.name}")
        self.assertEqual(conversation.order_title, f"{theme.name} · Grande Plus")
        self.assertEqual(
            conversation.order_detail,
            f"4 monigotes · con marco · semana {week.date_start.isocalendar()[1]}",
        )
        self.assertEqual(conversation.order_stage_label, "Pendiente de pago")
        self.assertEqual(conversation.order_stage_tone, "pay")
        self.assertTrue(conversation.order_hold.startswith("Reserva hasta el "))
        self.assertEqual(conversation.order_total, order.amount_total)
