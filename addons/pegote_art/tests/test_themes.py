"""Temáticas del asistente (P3.5).

Una temática del catálogo se guarda y la conversación puede seguir. Una temática
nueva, o un fondo figurativo, no se inventa: se explica con un texto fijo y se
pasa a una persona. ``reply()`` sigue sin llamar al modelo.
"""

from pathlib import Path

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.pegote_art.services import engine, tools
from odoo.addons.pegote_art.services.prompt import system_prompt
from odoo.addons.pegote_art.services.themes import EXPLAIN_BOTH, EXPLAIN_FIGURATIVE, EXPLAIN_NEW

from .common import PegoteCase


@tagged("post_install", "-at_install", "pegote")
class TestThemes(PegoteCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.futbol = cls.env.ref("pegote_art.tematica_futbol")
        cls.hockey = cls.env["pegote.tematica"].create(
            {
                "name": "Hockey P3.5",
                "element_ids": [Command.create({"name": "Olas", "rule": "forbidden"})],
            }
        )

    def _conversation(self):
        return self.env["pegote.conversacion"].with_user(self.agent).create({"name": "Prueba P3.5"})

    def _call(self, conversation, arguments):
        return tools.call(conversation.env, "tematica", arguments, conversation)

    def test_decision_does_not_call_a_model(self):
        for module in (tools, engine):
            source = Path(module.__file__).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"(?im)^\s*(import|from)\s+(stripe|anthropic)\b")
        theme_source = Path(tools.themes.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(theme_source, r"(?im)^\s*(import|from)\s+(stripe|anthropic)\b")
        self.assertIn("tematica", tools.TOOL_NAMES)

    def test_existing_theme_is_saved_and_the_conversation_can_continue(self):
        conversation = self._conversation()
        saved = self._call(conversation, {"name": "futbol"})
        order = conversation.order_id
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["result"], "continue")
        self.assertFalse(saved["escalate"])
        self.assertFalse(saved["message"])
        self.assertEqual(order.tematica_id, self.futbol)
        self.assertEqual(saved["tematica"], "Fútbol")
        self.assertFalse(conversation.handed_off)
        self.assertEqual(order.conversation_phase, "information")
        order.write({"pegote_size": "small", "conversation_phase": "availability"})
        self.assertEqual(order.conversation_phase, "availability")
        self.assertEqual(engine.reply(conversation), engine.PENDING_REPLY)

    def test_new_theme_is_explained_and_handed_off_without_being_created(self):
        conversation = self._conversation()
        handed = self._call(conversation, {"name": "Boda en la playa"})
        order = conversation.order_id
        self.assertTrue(handed["ok"])
        self.assertEqual(handed["result"], "new")
        self.assertTrue(handed["escalate"])
        self.assertEqual(handed["message"], EXPLAIN_NEW)
        self.assertNotIn("Odoo", handed["message"])
        self.assertNotIn("€", handed["message"])
        self.assertFalse(order.tematica_id)
        self.assertFalse(self.env["pegote.tematica"].search_count([("name", "=", "Boda en la playa")]))
        self.assertTrue(conversation.handed_off)
        self.assertIn("Boda en la playa", conversation.handoff_reason)
        activity = self._activities(order, "pegote_art.mail_activity_type_handoff")
        self.assertEqual(len(activity), 1)
        self.assertIn(EXPLAIN_NEW, activity.note)
        self._call(conversation, {"name": "Otra temática nueva"})
        self.assertEqual(len(self._activities(order, "pegote_art.mail_activity_type_handoff")), 1)
        with self.assertRaises(UserError):
            order.write({"pegote_size": "small", "conversation_phase": "availability"})

    def test_figurative_background_is_explained_even_on_a_known_theme(self):
        conversation = self._conversation()
        handed = self._call(conversation, {"name": "Pádel", "fondo": "un estadio"})
        self.assertEqual(handed["result"], "figurative")
        self.assertEqual(handed["message"], EXPLAIN_FIGURATIVE)
        self.assertIn("de colores", handed["message"])
        self.assertNotIn("Odoo", handed["message"])
        self.assertEqual(conversation.order_id.tematica_id, self.env.ref("pegote_art.tematica_padel"))
        self.assertTrue(conversation.handed_off)
        self.assertEqual(conversation.order_id.conversation_phase, "information")
        note = self._activities(conversation.order_id, "pegote_art.mail_activity_type_handoff").note
        self.assertIn(EXPLAIN_FIGURATIVE, note)

    def test_colors_continue_and_a_theme_rule_does_not_apply_to_another(self):
        colors = self._conversation()
        kept = self._call(colors, {"name": "Fútbol", "fondo": "rojo y azul"})
        self.assertEqual(kept["result"], "continue")
        self.assertFalse(colors.handed_off)
        self.assertEqual(colors.order_id.tematica_id, self.futbol)
        only_colors = self._conversation()
        self.assertEqual(self._call(only_colors, {"fondo": "colores vino y crema"})["result"], "continue")
        self.assertFalse(only_colors.order_id.tematica_id)
        self.assertEqual(only_colors.order_id.pegote_details, "colores vino y crema")
        other = self._conversation()
        self.assertEqual(self._call(other, {"name": "Fútbol", "fondo": "con olas"})["result"], "continue")
        own = self._conversation()
        waves = self._call(own, {"name": "Hockey P3.5", "fondo": "con olas"})
        self.assertEqual(waves["result"], "figurative")
        self.assertEqual(own.order_id.tematica_id, self.hockey)

    def test_details_are_kept_in_the_order(self):
        """Alberto, 2026-12-13: «quiero que tenga tres ruedas» quedaba «apuntado» sin guardarse."""
        conversation = self._conversation()
        saved = self._call(conversation, {"name": "Fútbol", "fondo": "la portería con tres balones"})
        order = conversation.order_id
        self.assertEqual(saved["result"], "continue")
        self.assertEqual(saved["detalles"], "la portería con tres balones")
        self._call(conversation, {"fondo": "rojo y azul"})
        self._call(conversation, {"fondo": "Rojo y azul "})
        self.assertEqual(order.pegote_details, "la portería con tres balones\nrojo y azul")
        self.assertIn("rojo y azul", tools.order_state(conversation))
        # Un fondo figurativo no se hace: no se apunta.
        self._call(conversation, {"name": "Fútbol", "fondo": "un estadio"})
        self.assertNotIn("estadio", order.pegote_details)

    def test_new_theme_with_a_figurative_background_explains_both(self):
        conversation = self._conversation()
        handed = self._call(conversation, {"name": "Boda", "fondo": "un paisaje"})
        self.assertEqual(handed["result"], "both")
        self.assertEqual(handed["message"], EXPLAIN_BOTH)
        self.assertFalse(conversation.order_id.tematica_id)
        self.assertTrue(conversation.handed_off)
        self.assertFalse(self.env["pegote.tematica"].search_count([("name", "=", "Boda")]))

    def test_archived_theme_is_treated_as_new(self):
        self.hockey.action_archive()
        conversation = self._conversation()
        handed = self._call(conversation, {"name": "hockey p3.5"})
        self.assertEqual(handed["result"], "new")
        self.assertFalse(conversation.order_id.tematica_id)

    def test_missing_arguments_fail_and_the_prompt_lists_the_catalog(self):
        conversation = self._conversation()
        missing = self._call(conversation, {})
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"], "invalid")
        self.assertFalse(conversation.handed_off)
        body = system_prompt(self.env)
        self.assertIn("Fútbol", body)
        self.assertIn("Pádel", body)
        self.assertIn("tematica", body)
        self.assertIn("No crees temáticas", body)
        self.assertNotIn("Odoo", body)
        self.assertNotIn("€", body)
        self.assertNotIn("190", body)
