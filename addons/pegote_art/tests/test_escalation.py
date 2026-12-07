"""Escalado y pausa del asistente (P3.9).

Los casos de la maqueta 3c («Te pasa la conversación cuando…») se encienden y
se apagan; los fijos (fuera de alcance, pedir una persona, fondo figurativo)
pasan siempre. Una conversación que lleva una persona, o un asistente
apagado, no recibe respuesta. No llama al modelo.
"""

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.pegote_art.services import engine, escalation, themes, tools
from odoo.addons.pegote_art.services.prompt import system_prompt

from .common import PegoteCase


@tagged("post_install", "-at_install", "pegote")
class TestEscalation(PegoteCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prompt = cls.env["pegote.prompt"]._current()
        cls.full_week = cls._week(offset=2, capacity=0)

    def _conversation(self):
        return self.env["pegote.conversacion"].with_user(self.agent).create({"name": "Prueba P3.9"})

    def _call(self, conversation, name, arguments=None):
        return tools.call(conversation.env, name, arguments, conversation)

    def _handoffs(self, order):
        return self._activities(order, "pegote_art.mail_activity_type_handoff")

    def _replies(self, conversation):
        return conversation.message_ids.filtered(lambda message: message.role == "assistant")

    def test_defaults_follow_the_mockup_and_only_an_admin_changes_them(self):
        self.assertTrue(self.prompt.bot_active)
        for code in ("payment", "new_theme", "custom_size", "complaint"):
            self.assertTrue(escalation.enabled(self.env, code), code)
        self.assertFalse(escalation.enabled(self.env, "full_week"))
        for code in ("figurative", "out_of_scope", "person"):
            self.assertTrue(escalation.enabled(self.env, code), code)

        conversation = self._conversation()
        with self.assertRaises(UserError):
            conversation.with_context(pegote_handoff="complaint").action_toggle_handoff()
        with self.assertRaises(UserError):
            conversation.with_context(pegote_bot_active=False).action_set_bot_active()

        as_admin = conversation.with_user(self.admin)
        as_admin.with_context(pegote_handoff="full_week").action_toggle_handoff()
        self.assertTrue(self.prompt.handoff_full_week)
        as_admin.invalidate_recordset()
        self.assertTrue(as_admin.handoff_full_week)
        with self.assertRaises(UserError):
            self.prompt.with_user(self.admin).toggle_handoff("unknown")

    def test_handed_off_conversation_is_silent_until_it_is_given_back(self):
        conversation = self._conversation()
        conversation.post_customer_text("Hola")
        self.assertEqual(len(self._replies(conversation)), 1)

        handed = self._call(conversation, "escalar", {"motivo": "person", "reason": "Quiere hablar con alguien"})
        self.assertTrue(handed["ok"])
        self.assertEqual(handed["message"], escalation.HANDOFF_MESSAGE)
        self.assertIn("Pide hablar con una persona", conversation.handoff_reason)

        conversation.post_customer_text("¿Hay alguien?")
        self.assertEqual(len(self._replies(conversation)), 1, "Pausado: el asistente no contesta.")
        self.assertEqual(engine.reply(conversation), "")

        conversation.action_resume_assistant()
        self.assertFalse(conversation.handed_off)
        self.assertFalse(conversation.handoff_reason)
        conversation.post_customer_text("Ya está")
        self.assertEqual(len(self._replies(conversation)), 2)

    def test_switched_off_assistant_answers_nobody(self):
        conversation = self._conversation()
        conversation.with_user(self.admin).with_context(pegote_bot_active=False).action_set_bot_active()
        self.assertFalse(self.prompt.bot_active)
        conversation.post_customer_text("Hola")
        self.assertFalse(self._replies(conversation))
        self.assertFalse(conversation.handed_off, "Apagar no pasa cada conversación a una persona.")

        self.prompt.with_user(self.admin).set_bot_active(True)
        conversation.post_customer_text("¿Sigues?")
        self.assertEqual(len(self._replies(conversation)), 1)

    def test_complaint_follows_its_switch_and_out_of_scope_always_passes(self):
        conversation = self._conversation()
        self._call(conversation, "guardar_pedido", {"size": "small"})
        order = conversation.order_id

        self.prompt.handoff_complaint = False
        refused = self._call(conversation, "escalar", {"motivo": "complaint", "reason": "Llega tarde"})
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"], "not_enabled")
        self.assertFalse(conversation.handed_off)
        self.assertFalse(self._handoffs(order))

        self.assertEqual(
            self._call(conversation, "escalar", {"motivo": "nope", "reason": "x"})["error"],
            "invalid",
        )

        self.prompt.handoff_complaint = True
        handed = self._call(conversation, "escalar", {"motivo": "complaint", "reason": "Llega tarde"})
        self.assertTrue(handed["handed_off"])
        self.assertEqual(conversation.handoff_reason, "Hay una queja: Llega tarde")
        self.assertEqual(len(self._handoffs(order)), 1)

        other = self._conversation()
        self.prompt.write({escalation.CASE_FIELDS[code]: False for code, _label in escalation.CASES})
        self.assertTrue(self._call(other, "escalar", {"reason": "Quiere un mural"})["handed_off"])
        self.assertIn("Fuera de alcance", other.handoff_reason)

    def test_new_theme_switch_and_figurative_background(self):
        conversation = self._conversation()
        self.prompt.handoff_new_theme = False
        kept = self._call(conversation, "tematica", {"name": "Petanca submarina"})
        self.assertFalse(kept["escalate"])
        self.assertFalse(kept["handed_off"])
        self.assertEqual(kept["message"], themes.EXPLAIN_NEW_CATALOG)

        figurative = self._call(conversation, "tematica", {"fondo": "un paisaje con montañas"})
        self.assertTrue(figurative["escalate"], "El fondo figurativo pasa siempre.")
        self.assertTrue(conversation.handed_off)

        other = self._conversation()
        self.prompt.handoff_new_theme = True
        self.assertTrue(self._call(other, "tematica", {"name": "Petanca submarina"})["handed_off"])

    def test_custom_size_passes_and_manual_quote_stays(self):
        conversation = self._conversation()
        saved = self._call(conversation, "guardar_pedido", {"size": "custom"})
        order = conversation.order_id
        self.assertTrue(saved["handed_off"])
        self.assertEqual(saved["message"], escalation.HANDOFF_MESSAGE)
        self.assertEqual(conversation.handoff_reason, "Medida especial")
        self.assertEqual(len(self._handoffs(order)), 1)

        quiet = self._conversation()
        self.prompt.handoff_custom_size = False
        saved = self._call(quiet, "guardar_pedido", {"size": "custom"})
        self.assertFalse(saved["handed_off"])
        self.assertIsNone(saved["message"])
        self.assertFalse(self._handoffs(quiet.order_id))
        self.assertTrue(
            self._activities(quiet.order_id, "pegote_art.mail_activity_type_manual_quote"),
            "El presupuesto manual lo sigue preparando una persona.",
        )

    def test_full_week_passes_only_when_switched_on(self):
        conversation = self._conversation()
        refused = self._call(conversation, "guardar_pedido", {"size": "small", "semana_id": self.full_week.id})
        self.assertEqual(refused["error"], "no_room")
        self.assertFalse(conversation.handed_off)
        self.assertEqual(conversation.order_id.pegote_size, "small", "Lo demás se guarda aunque la semana no.")

        self.prompt.handoff_full_week = True
        handed = self._call(conversation, "guardar_pedido", {"semana_id": self.full_week.id})
        self.assertFalse(handed["ok"])
        self.assertTrue(handed["handed_off"])
        self.assertEqual(handed["message"], escalation.HANDOFF_MESSAGE)
        self.assertIn("Semana llena", conversation.handoff_reason)
        self.assertFalse(conversation.order_id.semana_id)

    def test_payment_failure_hook(self):
        conversation = self._conversation()
        self._call(conversation, "guardar_pedido", {"size": "small"})
        order = conversation.order_id
        self.assertTrue(escalation.payment_failed(order, "Tarjeta rechazada"))
        self.assertEqual(conversation.handoff_reason, "Falla un pago: Tarjeta rechazada")
        self.assertEqual(len(self._handoffs(order)), 1)

        lonely = self._order()
        self.prompt.handoff_payment = False
        self.assertFalse(escalation.payment_failed(lonely))
        self.assertFalse(self._handoffs(lonely))

    def test_prompt_tells_when_to_escalate(self):
        body = system_prompt(self.env)
        self.assertIn("llama a escalar", body)
        self.assertNotIn("Odoo", body)
        self.assertNotIn("€", body)
        for message in (escalation.HANDOFF_MESSAGE, themes.EXPLAIN_NEW_CATALOG):
            self.assertNotIn("Odoo", message)
